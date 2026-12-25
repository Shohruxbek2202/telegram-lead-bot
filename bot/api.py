"""Dashboard uchun faqat-o'qish JSON API (Vercel dashboard shu yerdan oladi).

GET /api/data  (Authorization: Bearer DASHBOARD_API_TOKEN) — leadlar va CAPI eventlar. Handler: api/data.py
"""
import json
import logging

from .config import STATUS_BY_KEY

log = logging.getLogger("api")


def _mask_phone(p: str) -> str:
    return p[:-7] + "***" + p[-4:] if p and len(p) > 7 else p


def snapshot(app, limit: int = 2000) -> dict:
    cfg, db = app.cfg, app.db
    leads = db.query(
        "SELECT lead_id,created_time,form_id,form_name,campaign_id,campaign_name,adset_name,ad_id,ad_name,platform,name,phone,"
        "status,status_by,status_at FROM leads ORDER BY created_time DESC LIMIT %s", (limit,))
    events = db.query(
        'SELECT e.id,e.lead_id,e.status,e."user",e.at,e.capi_ok,e.capi_resp,l.form_id,l.form_name,l.name '
        "FROM events e LEFT JOIN leads l ON l.lead_id=e.lead_id ORDER BY e.id DESC LIMIT %s", (limit,))
    for l in leads:
        l["phone"] = _mask_phone(l["phone"] or "")
    for e in events:
        e["event_name"] = STATUS_BY_KEY[e["status"]].event_name if e["status"] in STATUS_BY_KEY else e["status"]
        e["pixel"] = cfg.dataset_for(e.pop("form_id") or "")
        resp = e.pop("capi_resp") or ""
        try:
            body = json.loads(resp)
            e["fbtrace_id"] = body.get("fbtrace_id") or body.get("error", {}).get("fbtrace_id", "")
            e["error"] = "" if e["capi_ok"] else body.get("error", {}).get("message", resp[:200])
        except ValueError:
            e["fbtrace_id"], e["error"] = "", "" if e["capi_ok"] else resp[:200]
    return {
        "statuses": [{"key": s.key, "label": s.label, "event_name": s.event_name} for s in STATUS_BY_KEY.values()],
        "test_mode": bool(cfg.test_event_codes),
        "tz_offset_hours": cfg.tz_offset_hours,
        "leads": leads,
        "events": events,
        "ad_spend": app.ad_spend_rows(),
    }
