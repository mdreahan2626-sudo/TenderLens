from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from playwright.async_api import async_playwright

from app.db import get_db
from app.services.pdf_parser import chunk_pages
from app.services.poller import refresh_deadline_alerts
from app.services.rag import get_rag_engine


def _parse_gem_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    # GeM dates often look like "18-12-2026 17:00:00" or "2026-12-18"
    m_dmy = re.search(r"(\d{2})-(\d{2})-(\d{4})", raw)
    if m_dmy:
        d, m, y = m_dmy.groups()
        return f"{y}-{m}-{d}"
    m_ymd = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m_ymd:
        return m_ymd.group(0)
    return None


async def sync_live_gem_tenders(max_items: int = 10, search_keyword: str = "") -> Dict[str, Any]:
    """
    Use headless Chromium (Playwright) to open GeM's public All Bids page
    and capture the live active tender feed without bypassing any CAPTCHA.
    """
    captured_bids: List[Dict[str, Any]] = []
    error_note: Optional[str] = None

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
        )
        page = await context.new_page()

        async def handle_response(response):
            if "all-bids-data" in response.url and response.status == 200:
                try:
                    data = await response.json()
                    docs = (
                        data.get("response", {})
                        .get("response", {})
                        .get("docs", [])
                    )
                    if isinstance(docs, list):
                        captured_bids.extend(docs)
                except Exception:
                    pass

        page.on("response", handle_response)

        try:
            await page.goto("https://bidplus.gem.gov.in/all-bids", wait_until="networkidle", timeout=35000)
            # If keyword provided, type into GeM search box and trigger search
            if search_keyword.strip():
                search_input = page.locator("#searchBid")
                if await search_input.count() > 0:
                    await search_input.fill(search_keyword.strip())
                    await page.locator("#searchBidRA").click()
                    await page.wait_for_timeout(3000)
            else:
                await page.wait_for_timeout(2500)

            # Fallback: if XHR interception missed, parse rendered bid cards from DOM
            if not captured_bids:
                cards = page.locator(".card")
                count = await cards.count()
                for i in range(min(count, max_items)):
                    text = (await cards.nth(i).inner_text()).strip()
                    if "GEM/" in text:
                        bid_match = re.search(r"(GEM/\d{4}/[A-Z]/\d+)", text)
                        bid_no = bid_match.group(1) if bid_match else f"GEM-LIVE-{i+1}"
                        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                        captured_bids.append(
                            {
                                "b_bid_number": [bid_no],
                                "b_category_name": [lines[1] if len(lines) > 1 else "GeM Live Tender"],
                                "ba_official_details_deptName": ["Government Department (GeM)"],
                                "final_end_date_sort": [text],
                                "raw_card_text": text,
                            }
                        )
        except Exception as exc:
            error_note = str(exc)
        finally:
            await browser.close()

    if not captured_bids:
        return {
            "status": "no_data",
            "fetched": 0,
            "inserted": 0,
            "note": error_note or "No live bids captured from GeM public listing.",
        }

    db = get_db()
    rag = get_rag_engine()
    inserted = 0
    updated = 0

    for doc in captured_bids[:max_items]:
        raw_bid_no = doc.get("b_bid_number")
        bid_no = raw_bid_no[0] if isinstance(raw_bid_no, list) and raw_bid_no else str(raw_bid_no or "")
        if not bid_no:
            continue
        tender_id = bid_no.replace("/", "-")

        exists = await db["tenders"].find_one({"tender_id": tender_id})

        cat = doc.get("b_category_name")
        title = cat[0] if isinstance(cat, list) and cat else str(cat or f"GeM Tender {bid_no}")
        dept_raw = doc.get("ba_official_details_deptName") or doc.get("ba_official_details_minName")
        dept = dept_raw[0] if isinstance(dept_raw, list) and dept_raw else str(dept_raw or "Government of India (GeM)")

        end_raw = doc.get("final_end_date_sort") or doc.get("b_bid_end_date")
        end_str = end_raw[0] if isinstance(end_raw, list) and end_raw else str(end_raw or "")
        closing_date = _parse_gem_date(end_str)

        if exists:
            # Update existing tender if closing date, title, or department changed on GeM
            if (
                exists.get("closing_date") != closing_date
                or exists.get("title") != title
                or exists.get("department") != dept
            ):
                await db["tenders"].update_one(
                    {"tender_id": tender_id},
                    {
                        "$set": {
                            "title": title,
                            "department": dept,
                            "closing_date": closing_date,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        }
                    },
                )
                updated += 1
            continue

        qty_raw = doc.get("b_total_quantity")
        qty = qty_raw[0] if isinstance(qty_raw, list) and qty_raw else qty_raw

        summary_text = (
            f"Live GeM Bid {bid_no} for {title}. "
            f"Department: {dept}. "
            + (f"Quantity: {qty}. " if qty else "")
            + (f"Closing Date: {closing_date}." if closing_date else "")
        )

        raw_card = doc.get("raw_card_text") or summary_text
        pages = [
            {
                "page_number": 1,
                "text": (
                    f"Live GeM Portal Listing\n"
                    f"Bid Number: {bid_no}\n"
                    f"Category / Title: {title}\n"
                    f"Ministry / Department: {dept}\n"
                    f"Quantity: {qty or 'See GeM Bid'}\n"
                    f"Bid End Date: {end_str or closing_date or 'Check GeM Portal'}\n"
                    f"Source URL: https://bidplus.gem.gov.in/all-bids\n\n"
                    f"{raw_card}"
                ),
            }
        ]

        chunks = chunk_pages(
            pages=pages,
            tender_id=tender_id,
            tender_title=title,
            doc_type="GeM Live Feed",
        )
        indexed = await rag.index_chunks(chunks)

        tender_doc: Dict[str, Any] = {
            "tender_id": tender_id,
            "title": title,
            "portal_source": "GeM (Live)",
            "department": dept,
            "state": "Central / All India",
            "estimated_value_lakhs": None,
            "emd_amount_inr": None,
            "closing_date": closing_date,
            "total_pages": 1,
            "total_chunks": indexed,
            "doc_type": "GeM Live Feed",
            "summary": summary_text,
            "eligibility": {
                "min_turnover_lakhs": None,
                "min_experience_years": None,
                "msme_exemption": True,
                "startup_exemption": True,
                "required_certifications": ["Udyam Registration"],
                "required_documents": ["GST Certificate", "PAN Card"],
                "technical_requirements": [title],
                "past_performance_clause": "Upload the full GeM Bid PDF from bidplus.gem.gov.in for complete clause-by-clause extraction.",
            },
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db["tenders"].insert_one(dict(tender_doc))
        inserted += 1

    await refresh_deadline_alerts()
    return {
        "status": "synced",
        "fetched": len(captured_bids),
        "inserted": inserted,
        "updated": updated,
    }
