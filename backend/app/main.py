from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import close_mongo_connection, connect_to_mongo, get_db
from app.models import (
    AlertItem,
    BidReadinessChecklist,
    BusinessProfile,
    CompareRequest,
    EligibilityCriteria,
    RagQueryRequest,
    RagQueryResponse,
    RecommendationItem,
    TenderCreateResponse,
)
from app.services.live_sync import sync_live_gem_tenders
from app.services.llm import get_gemini
from app.services.matcher import build_bid_readiness_checklist, evaluate_tender_for_profile
from app.services.pdf_parser import chunk_pages, extract_pages_from_pdf
from app.services.poller import refresh_deadline_alerts
from app.services.rag import get_rag_engine

scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_to_mongo()
    # Refresh deadline alerts on startup and auto-sync live GeM tenders every 30 minutes
    await refresh_deadline_alerts()
    scheduler.add_job(refresh_deadline_alerts, "interval", minutes=30, id="deadline_poller", replace_existing=True)
    scheduler.add_job(sync_live_gem_tenders, "interval", minutes=30, kwargs={"max_items": 10}, id="live_gem_sync", replace_existing=True)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)
    await close_mongo_connection()


app = FastAPI(
    title="TenderLens API",
    description="AI Tender Intelligence & Bid Assistant for Indian MSMEs",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> Dict[str, Any]:
    db = get_db()
    tender_count = await db["tenders"].count_documents({})
    chunk_count = await db["chunks"].count_documents({})
    return {
        "status": "ok",
        "mongodb": "connected",
        "tenders": tender_count,
        "indexed_chunks": chunk_count,
    }


@app.post("/api/tenders/upload", response_model=List[TenderCreateResponse])
async def upload_tenders(files: List[UploadFile] = File(...)) -> List[TenderCreateResponse]:
    db = get_db()
    gemini = get_gemini()
    rag = get_rag_engine()
    results: List[TenderCreateResponse] = []

    for upload in files:
        if not upload.filename or not upload.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail=f"Only PDF files are supported: {upload.filename}")

        tender_id = f"TND-{uuid.uuid4().hex[:8].upper()}"
        dest_path = Path(settings.upload_dir) / f"{tender_id}_{upload.filename}"
        content = await upload.read()
        dest_path.write_bytes(content)

        pages = extract_pages_from_pdf(str(dest_path))
        if not pages:
            raise HTTPException(status_code=400, detail=f"Could not extract text from {upload.filename} (scanned image PDFs need OCR).")

        extracted = gemini.extract_tender_metadata(pages, upload.filename)
        title = extracted.get("title") or upload.filename.replace(".pdf", "")
        doc_type = extracted.get("doc_type") or "NIT/RFP"
        elig_raw = extracted.get("eligibility") or {}
        eligibility = EligibilityCriteria(**elig_raw)

        chunks = chunk_pages(
            pages=pages,
            tender_id=tender_id,
            tender_title=title,
            doc_type=doc_type,
        )
        indexed_count = await rag.index_chunks(chunks)

        tender_doc: Dict[str, Any] = {
            "tender_id": tender_id,
            "title": title,
            "filename": upload.filename,
            "portal_source": extracted.get("portal_source") or "Uploaded PDF",
            "department": extracted.get("department"),
            "state": extracted.get("state") or "Central / All India",
            "estimated_value_lakhs": extracted.get("estimated_value_lakhs"),
            "emd_amount_inr": extracted.get("emd_amount_inr"),
            "closing_date": extracted.get("closing_date"),
            "total_pages": len(pages),
            "total_chunks": indexed_count,
            "doc_type": doc_type,
            "summary": extracted.get("summary"),
            "eligibility": eligibility.model_dump(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db["tenders"].insert_one(dict(tender_doc))
        results.append(TenderCreateResponse(**tender_doc))

    await refresh_deadline_alerts()
    return results


@app.get("/api/tenders", response_model=List[TenderCreateResponse])
async def list_tenders(
    state: Optional[str] = Query(default=None),
    msme_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
) -> List[TenderCreateResponse]:
    db = get_db()
    query: Dict[str, Any] = {}
    if state and state != "All":
        query["state"] = {"$regex": state, "$options": "i"}
    if msme_only:
        query["eligibility.msme_exemption"] = True
    if search:
        query["$or"] = [
            {"title": {"$regex": search, "$options": "i"}},
            {"department": {"$regex": search, "$options": "i"}},
            {"tender_id": {"$regex": search, "$options": "i"}},
        ]
    docs = await db["tenders"].find(query, {"_id": 0}).sort("created_at", -1).to_list(length=200)
    return [TenderCreateResponse(**d) for d in docs]


@app.get("/api/tenders/{tender_id}", response_model=TenderCreateResponse)
async def get_tender(tender_id: str) -> TenderCreateResponse:
    db = get_db()
    doc = await db["tenders"].find_one({"tender_id": tender_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Tender not found")
    return TenderCreateResponse(**doc)


@app.delete("/api/tenders/{tender_id}")
async def delete_tender(tender_id: str) -> Dict[str, str]:
    db = get_db()
    rag = get_rag_engine()
    res = await db["tenders"].delete_one({"tender_id": tender_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Tender not found")
    await rag.delete_tender_chunks(tender_id)
    await refresh_deadline_alerts()
    return {"status": "deleted", "tender_id": tender_id}


@app.post("/api/tenders/compare")
async def compare_tenders(req: CompareRequest) -> Dict[str, Any]:
    db = get_db()
    if len(req.tender_ids) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 tenders to compare")
    tenders = await db["tenders"].find({"tender_id": {"$in": req.tender_ids}}, {"_id": 0}).to_list(length=10)
    if len(tenders) < 2:
        raise HTTPException(status_code=404, detail="One or more selected tenders were not found")
    return {"tenders": tenders}


@app.post("/api/profile", response_model=BusinessProfile)
async def save_profile(profile: BusinessProfile) -> BusinessProfile:
    db = get_db()
    profile.updated_at = datetime.now(timezone.utc).isoformat()
    data = profile.model_dump()
    await db["business_profiles"].update_one(
        {"profile_id": profile.profile_id},
        {"$set": data},
        upsert=True,
    )
    return profile


@app.get("/api/profile", response_model=BusinessProfile)
async def get_profile() -> BusinessProfile:
    db = get_db()
    doc = await db["business_profiles"].find_one({"profile_id": "default"}, {"_id": 0})
    if not doc:
        # Sensible default Indian MSME profile
        default_profile = BusinessProfile(
            profile_id="default",
            company_name="Aarav Tech & Infra Solutions Pvt Ltd",
            annual_turnover_lakhs=120.0,
            years_of_experience=4,
            is_msme=True,
            is_startup=True,
            certifications=["Udyam Registration", "GST Registration", "ISO 9001:2015"],
            available_documents=["PAN Card", "GST Certificate", "Audited Balance Sheet (3 Years)", "ITR (3 Years)", "Work Orders"],
            preferred_states=["Maharashtra", "Delhi", "Karnataka", "Central / All India"],
            domain_keywords=["IT", "Cloud", "Hardware", "Solar", "AMC"],
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        await db["business_profiles"].insert_one(default_profile.model_dump())
        return default_profile
    return BusinessProfile(**doc)


@app.get("/api/recommendations", response_model=List[RecommendationItem])
async def get_recommendations() -> List[RecommendationItem]:
    db = get_db()
    profile = await get_profile()
    tenders = await db["tenders"].find({}, {"_id": 0}).to_list(length=200)
    recs = [evaluate_tender_for_profile(t, profile) for t in tenders]
    recs.sort(key=lambda r: r.match_score, reverse=True)
    return recs


@app.get("/api/tenders/{tender_id}/checklist", response_model=BidReadinessChecklist)
async def get_checklist(tender_id: str) -> BidReadinessChecklist:
    db = get_db()
    tender = await db["tenders"].find_one({"tender_id": tender_id}, {"_id": 0})
    if not tender:
        raise HTTPException(status_code=404, detail="Tender not found")
    profile = await get_profile()
    return build_bid_readiness_checklist(tender, profile)


@app.post("/api/rag/query", response_model=RagQueryResponse)
async def rag_query(req: RagQueryRequest) -> RagQueryResponse:
    rag = get_rag_engine()
    return await rag.query(
        query=req.query,
        tender_ids=req.tender_ids,
        doc_type=req.doc_type,
        top_k=req.top_k,
        use_decomposition=req.use_decomposition,
        use_reranker=req.use_reranker,
    )


@app.get("/api/alerts", response_model=List[AlertItem])
async def get_alerts() -> List[AlertItem]:
    db = get_db()
    alerts = await db["alerts"].find({}, {"_id": 0}).sort("days_remaining", 1).to_list(length=100)
    return [AlertItem(**a) for a in alerts]


@app.post("/api/tenders/sync-live")
async def sync_live_tenders(
    keyword: str = Query(default=""),
    max_items: int = Query(default=8, ge=1, le=25),
) -> Dict[str, Any]:
    return await sync_live_gem_tenders(max_items=max_items, search_keyword=keyword)


@app.post("/api/tenders/seed-demo")
async def seed_demo_tenders() -> Dict[str, Any]:
    """Seed 3 realistic Indian GeM/CPPP tenders with page-level chunks so users can test immediately."""
    db = get_db()
    rag = get_rag_engine()
    now_date = datetime.now(timezone.utc).date()

    demo_tenders = [
        {
            "tender_id": "GEM-2026-88412",
            "title": "Supply & Installation of Smart Classroom Interactive Panels (Maharashtra)",
            "portal_source": "GeM",
            "department": "Maharashtra School Education Dept",
            "state": "Maharashtra",
            "estimated_value_lakhs": 85.0,
            "emd_amount_inr": 170000.0,
            "closing_date": (now_date + timedelta(days=3)).isoformat(),
            "total_pages": 42,
            "doc_type": "GeM Bid",
            "summary": "Procurement and 3-year onsite AMC of 45 interactive flat panels across Pune & Nashik schools. MSMEs with Udyam registration receive EMD and turnover relaxation.",
            "eligibility": {
                "min_turnover_lakhs": 75.0,
                "min_experience_years": 3,
                "msme_exemption": True,
                "startup_exemption": True,
                "required_certifications": ["Udyam Registration", "ISO 9001:2015", "BIS Certification"],
                "required_documents": ["GST Certificate", "PAN Card", "Audited Balance Sheet (3 Years)", "OEM Authorization Certificate (MAF)", "Work Orders"],
                "technical_requirements": ["65-inch 4K UHD Interactive Panel", "Android 13 + Dual OS OPS Slot", "3 Years Onsite Comprehensive Warranty"],
                "past_performance_clause": "Executed at least 1 similar order of 40% value in last 3 years (relaxed for MSEs).",
            },
            "pages": [
                {"page_number": 1, "text": "GeM Bid Number: GEM/2026/B/88412. Buyer: Maharashtra School Education Department. Item: Supply, Installation and 3-Year Onsite AMC of 45 Interactive Flat Panels (65-inch 4K UHD). Estimated Bid Value: Rs. 85.00 Lakhs. Bid End Date: " + (now_date + timedelta(days=3)).isoformat() + " at 17:00 hrs."},
                {"page_number": 8, "text": "Section 3: Financial Eligibility & EMD. Average annual turnover of the bidder during the last 3 financial years should be at least Rs. 75 Lakhs. Earnest Money Deposit (EMD) of Rs. 1,70,000 is mandatory unless exempted. Micro and Small Enterprises (MSEs) holding valid Udyam Registration and DPIIT Startups are exempted from EMD and prior turnover/experience criteria subject to meeting quality specs."},
                {"page_number": 14, "text": "Section 4: Mandatory Documents Checklist. Bidders must upload: (1) Valid GST Certificate & PAN Card, (2) Audited Balance Sheets for last 3 years, (3) ISO 9001:2015 & BIS Certification, (4) Manufacturer Authorization Form (MAF) from OEM, (5) Past Work Orders / Completion Certificates."},
                {"page_number": 21, "text": "Section 6: Technical Specifications. Display Size: 65-inch 4K UHD (3840x2160), 20-point multi-touch, toughened anti-glare glass, minimum 400 nits brightness, Android 13 OS with i5 OPS slot, and 3 years onsite comprehensive warranty across Pune and Nashik districts."},
            ],
        },
        {
            "tender_id": "CPPP-2026-44109",
            "title": "Cloud Migration & Annual Maintenance of Citizen Grievance Portal",
            "portal_source": "CPPP",
            "department": "Ministry of Electronics & IT (NIC)",
            "state": "Central / All India",
            "estimated_value_lakhs": 140.0,
            "emd_amount_inr": 280000.0,
            "closing_date": (now_date + timedelta(days=6)).isoformat(),
            "total_pages": 68,
            "doc_type": "RFP",
            "summary": "24-month cloud hosting, Kubernetes migration, and L2/L3 support for a central citizen portal. Requires CERT-In empanelment or MeitY-empanelled cloud partner.",
            "eligibility": {
                "min_turnover_lakhs": 200.0,
                "min_experience_years": 5,
                "msme_exemption": False,
                "startup_exemption": False,
                "required_certifications": ["ISO 27001", "ISO 9001:2015", "CMMI Level 3"],
                "required_documents": ["GST Certificate", "PAN Card", "Audited Balance Sheet (3 Years)", "ITR (3 Years)", "CERT-In Security Audit Undertaking"],
                "technical_requirements": ["MeitY Empanelled Cloud Hosting", "99.95% Uptime SLA", "24x7 SOC Monitoring"],
                "past_performance_clause": "Must have completed 2 government IT/Cloud projects of Rs. 60 Lakhs each in the last 5 years.",
            },
            "pages": [
                {"page_number": 2, "text": "Notice Inviting Tender (CPPP-2026-44109). Organization: National Informatics Centre (NIC), MeitY. Scope: Cloud Migration, DevSecOps, and 24-month Maintenance of Citizen Grievance Portal. Estimated Cost: Rs. 1.40 Crore (140 Lakhs). Closing Date: " + (now_date + timedelta(days=6)).isoformat() + "."},
                {"page_number": 12, "text": "Clause 5.2 Eligibility Criteria (Strict - No Relaxation): Bidder must have a minimum average annual turnover of Rs. 200 Lakhs (Rs. 2 Crore) over the last 3 financial years and at least 5 years of experience in government cloud deployments. Due to critical national data sensitivity, MSME/Startup turnover and experience exemptions are NOT applicable for this tender."},
                {"page_number": 19, "text": "Clause 6.1 Mandatory Certifications & Documents: Active ISO 27001, ISO 9001:2015, and CMMI Level 3 certificates are mandatory. Submit GST, PAN, 3-year Audited Balance Sheets, 3-year ITR, and CERT-In security audit undertaking. EMD: Rs. 2,80,000 via Demand Draft or Bank Guarantee."},
            ],
        },
        {
            "tender_id": "GEM-2026-91205",
            "title": "Rooftop Solar Power Plant (150 kWp) Installation at District Hospital",
            "portal_source": "GeM",
            "department": "Karnataka Health & Family Welfare",
            "state": "Karnataka",
            "estimated_value_lakhs": 95.0,
            "emd_amount_inr": 190000.0,
            "closing_date": (now_date + timedelta(days=12)).isoformat(),
            "total_pages": 54,
            "doc_type": "NIT",
            "summary": "Design, supply, installation, and 5-year CMC of 150 kWp grid-tied rooftop solar plant. MSME EMD exemption is available.",
            "eligibility": {
                "min_turnover_lakhs": 90.0,
                "min_experience_years": 3,
                "msme_exemption": True,
                "startup_exemption": False,
                "required_certifications": ["MNRE Approved Channel Partner", "ISO 9001:2015"],
                "required_documents": ["GST Certificate", "PAN Card", "Audited Balance Sheet (3 Years)", "Electrical Contractor License", "Work Orders"],
                "technical_requirements": ["Mono-PERC Solar Modules >= 540Wp", "5-Year Comprehensive Maintenance Contract", "Net Metering Approval"],
                "past_performance_clause": "Minimum 100 kWp cumulative solar installation experience in last 3 years.",
            },
            "pages": [
                {"page_number": 1, "text": "Tender ID: GEM-2026-91205. Department: Karnataka Health & Family Welfare. Work: 150 kWp Grid-Tied Rooftop Solar Plant at District Hospital, Mysuru. Estimated Value: Rs. 95 Lakhs. Submission Deadline: " + (now_date + timedelta(days=12)).isoformat() + "."},
                {"page_number": 11, "text": "Eligibility & EMD: Minimum annual turnover Rs. 90 Lakhs and 3 years of solar EPC experience. EMD Rs. 1,90,000 is exempted for MSMEs with Udyam Registration. Electrical Contractor License and MNRE Channel Partner certificate are mandatory."},
            ],
        },
    ]

    inserted = 0
    for item in demo_tenders:
        exists = await db["tenders"].find_one({"tender_id": item["tender_id"]})
        if exists:
            continue
        pages = item.pop("pages")
        chunks = chunk_pages(
            pages=pages,
            tender_id=item["tender_id"],
            tender_title=item["title"],
            doc_type=item["doc_type"],
        )
        indexed = await rag.index_chunks(chunks)
        item["total_chunks"] = indexed
        item["created_at"] = datetime.now(timezone.utc).isoformat()
        await db["tenders"].insert_one(dict(item))
        inserted += 1

    await refresh_deadline_alerts()
    return {"status": "seeded", "inserted_tenders": inserted}
