from __future__ import annotations

from typing import Any, Dict, List

from app.models import (
    BidReadinessChecklist,
    BusinessProfile,
    ChecklistItem,
    RecommendationItem,
)


def _norm(items: List[str]) -> List[str]:
    return [i.strip().lower() for i in items if i and i.strip()]


def _has_match(required: str, available: List[str]) -> bool:
    req = required.lower()
    for avail in available:
        if req in avail or avail in req:
            return True
        # Common Indian business document keyword matching
        for token in ("gst", "pan", "udyam", "msme", "iso", "balance sheet", "itr", "emd", "work order", "experience"):
            if token in req and token in avail:
                return True
    return False


def evaluate_tender_for_profile(tender: Dict[str, Any], profile: BusinessProfile) -> RecommendationItem:
    elig = tender.get("eligibility", {}) or {}
    score = 100
    reasons: List[str] = []
    gaps: List[str] = []
    missing_docs: List[str] = []

    # 1. Turnover check
    min_turnover = elig.get("min_turnover_lakhs")
    msme_exempt = bool(elig.get("msme_exemption", False))
    startup_exempt = bool(elig.get("startup_exemption", False))
    exempted = (profile.is_msme and msme_exempt) or (profile.is_startup and startup_exempt)

    if min_turnover is not None:
        if profile.annual_turnover_lakhs >= float(min_turnover):
            reasons.append(f"Turnover ₹{profile.annual_turnover_lakhs}L meets minimum ₹{min_turnover}L")
        elif exempted:
            reasons.append(f"Turnover ₹{min_turnover}L requirement exempted under MSME/Startup relaxation")
        else:
            score -= 40
            gaps.append(f"Requires ₹{min_turnover}L turnover (yours: ₹{profile.annual_turnover_lakhs}L)")

    # 2. Experience check
    min_exp = elig.get("min_experience_years")
    if min_exp is not None:
        if profile.years_of_experience >= int(min_exp):
            reasons.append(f"{profile.years_of_experience} yrs experience meets {min_exp} yrs requirement")
        elif exempted:
            reasons.append(f"Experience ({min_exp} yrs) eligible for MSME/Startup relaxation")
        else:
            score -= 30
            gaps.append(f"Requires {min_exp} yrs experience (yours: {profile.years_of_experience} yrs)")

    # 3. Certifications & Documents
    avail_all = _norm(profile.certifications + profile.available_documents)
    if profile.is_msme:
        avail_all.extend(["udyam", "msme", "mse"])

    for cert in elig.get("required_certifications", []) or []:
        if not _has_match(cert, avail_all):
            score -= 10
            missing_docs.append(cert)
            gaps.append(f"Missing certification: {cert}")

    for doc in elig.get("required_documents", []) or []:
        if not _has_match(doc, avail_all):
            score -= 8
            missing_docs.append(doc)

    # 4. State preference bonus/check
    tender_state = (tender.get("state") or "").lower()
    if profile.preferred_states and tender_state and "central" not in tender_state and "all india" not in tender_state:
        if any(s.lower() in tender_state or tender_state in s.lower() for s in profile.preferred_states):
            reasons.append(f"Matches preferred state ({tender.get('state')})")
        else:
            score -= 10

    score = max(0, min(100, score))

    if score >= 75 and not any("turnover" in g.lower() or "experience" in g.lower() for g in gaps):
        status = "Eligible"
    elif score >= 45:
        status = "Partial Match"
    else:
        status = "Not Eligible"

    return RecommendationItem(
        tender_id=tender["tender_id"],
        title=tender["title"],
        department=tender.get("department"),
        state=tender.get("state"),
        closing_date=tender.get("closing_date"),
        estimated_value_lakhs=tender.get("estimated_value_lakhs"),
        match_score=score,
        status=status,
        reasons=reasons,
        missing_documents=list(dict.fromkeys(missing_docs)),
        gaps=gaps,
    )


def build_bid_readiness_checklist(tender: Dict[str, Any], profile: BusinessProfile) -> BidReadinessChecklist:
    elig = tender.get("eligibility", {}) or {}
    msme_exempt = bool(elig.get("msme_exemption", False))
    startup_exempt = bool(elig.get("startup_exemption", False))
    exempted = (profile.is_msme and msme_exempt) or (profile.is_startup and startup_exempt)
    avail_all = _norm(profile.certifications + profile.available_documents)
    if profile.is_msme:
        avail_all.extend(["udyam", "msme", "mse"])

    items: List[ChecklistItem] = []

    # Financial item
    min_turnover = elig.get("min_turnover_lakhs")
    if min_turnover is not None:
        if profile.annual_turnover_lakhs >= float(min_turnover):
            items.append(ChecklistItem(item=f"Annual Turnover >= ₹{min_turnover} Lakhs", category="Financial", status="Ready"))
        elif exempted:
            items.append(
                ChecklistItem(
                    item=f"Annual Turnover >= ₹{min_turnover} Lakhs",
                    category="Financial",
                    status="Exempted (MSME)",
                    note="Upload Udyam / Startup certificate to claim exemption",
                )
            )
        else:
            items.append(
                ChecklistItem(
                    item=f"Annual Turnover >= ₹{min_turnover} Lakhs",
                    category="Financial",
                    status="Missing",
                    note=f"Current turnover: ₹{profile.annual_turnover_lakhs}L",
                )
            )

    # EMD item
    emd = tender.get("emd_amount_inr")
    if emd:
        if exempted:
            items.append(
                ChecklistItem(
                    item=f"EMD Deposit (₹{int(emd):,})",
                    category="Financial",
                    status="Exempted (MSME)",
                    note="MSEs are typically exempted from EMD on GeM/CPPP with valid Udyam",
                )
            )
        else:
            items.append(ChecklistItem(item=f"EMD Deposit (₹{int(emd):,})", category="Financial", status="Verify", note="Arrange BG / e-EMD before deadline"))

    # Certifications
    for cert in elig.get("required_certifications", []) or []:
        ok = _has_match(cert, avail_all)
        items.append(ChecklistItem(item=cert, category="Certification", status="Ready" if ok else "Missing"))

    # Documents
    for doc in elig.get("required_documents", []) or []:
        ok = _has_match(doc, avail_all)
        items.append(ChecklistItem(item=doc, category="Document", status="Ready" if ok else "Missing"))

    # Technical requirements
    for tech in (elig.get("technical_requirements", []) or [])[:5]:
        items.append(ChecklistItem(item=tech, category="Technical", status="Verify", note="Confirm technical compliance sheet"))

    ready_count = sum(1 for i in items if i.status in ("Ready", "Exempted (MSME)"))
    total = len(items) or 1
    readiness_score = int(round((ready_count / total) * 100))

    overall_status = "Bid Ready" if readiness_score >= 80 else ("Needs Attention" if readiness_score >= 50 else "High Risk / Gaps")

    return BidReadinessChecklist(
        tender_id=tender["tender_id"],
        tender_title=tender["title"],
        readiness_score=readiness_score,
        overall_status=overall_status,
        items=items,
    )
