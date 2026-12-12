from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from app.db import get_db


async def refresh_deadline_alerts() -> List[Dict[str, Any]]:
    """Scan all tenders in MongoDB and generate deadline alerts for closing dates <= 14 days."""
    db = get_db()
    tenders = await db["tenders"].find({}, {"_id": 0}).to_list(length=500)
    now = datetime.now(timezone.utc).date()
    alerts: List[Dict[str, Any]] = []

    for t in tenders:
        closing_str = t.get("closing_date")
        if not closing_str:
            continue
        try:
            closing_date = datetime.strptime(closing_str[:10], "%Y-%m-%d").date()
        except ValueError:
            continue

        days_left = (closing_date - now).days
        if days_left < 0:
            severity = "critical"
            msg = f"Closed {abs(days_left)} day(s) ago ({closing_str})"
        elif days_left <= 3:
            severity = "critical"
            msg = f"Urgent: Closes in {days_left} day(s) on {closing_str}!"
        elif days_left <= 7:
            severity = "warning"
            msg = f"Closing soon: {days_left} day(s) left ({closing_str})"
        elif days_left <= 21:
            severity = "info"
            msg = f"Upcoming deadline in {days_left} days ({closing_str})"
        else:
            continue

        alerts.append(
            {
                "alert_id": f"alert_{t['tender_id']}",
                "tender_id": t["tender_id"],
                "tender_title": t["title"],
                "closing_date": closing_str,
                "days_remaining": days_left,
                "severity": severity,
                "message": msg,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    await db["alerts"].delete_many({})
    if alerts:
        await db["alerts"].insert_many([dict(a) for a in alerts])
    return alerts
