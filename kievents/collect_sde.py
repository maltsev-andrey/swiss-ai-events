"""Collector for swissdataevents.ch/events.json (rebuilt daily, free to reuse with a link back)."""
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from . import config
from .normalize import content_hash, dedup_key, parse_price, stated_language

log = logging.getLogger("kievents.collect")
ZRH = ZoneInfo("Europe/Zurich")
SOURCE = "swissdataevents"


def fetch(url=None):
    r = requests.get(url or config.SDE_URL, timeout=config.HTTP_TIMEOUT,
                     headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def _dt(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=ZRH)


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


def parse(payload, now=None):
    """Tolerant parser: accepts a bare list or {"events": [...], "lastScan": ...}."""
    now = now or datetime.now(timezone.utc)
    if isinstance(payload, dict):
        scan = _dt(payload.get("lastScan"))
        if scan and (now - scan).days > 2:
            log.warning("source lastScan is %s, older than 2 days: treating feed as stale", scan)
        records = payload.get("events") or payload.get("items") or []
    else:
        records = payload

    out, bad = [], 0
    for rec in records:
        try:
            start = _dt(rec.get("start"))
            title = (rec.get("title") or "").strip()
            if not start or not title:
                bad += 1
                continue
            is_free, price = parse_price(rec.get("cost"), rec.get("free"))
            ev = {
                "source": SOURCE,
                "source_id": str(rec.get("id") or ""),
                "title": title,
                "start_ts": start,
                "end_ts": _dt(rec.get("end")),
                "city": (rec.get("city") or "").strip() or None,
                "region": (rec.get("region") or "").strip() or None,
                "venue": (rec.get("venue") or "").strip() or None,
                "online": bool(rec.get("online")),
                "format": (rec.get("format") or "").strip() or None,
                "topics": _as_list(rec.get("topics")),
                "organiser": (rec.get("organiser") or "").strip() or None,
                "description": (rec.get("description") or "").strip() or None,
                "cost_text": (rec.get("cost") or "").strip() or None,
                "is_free": is_free,
                "price_chf": price,
                "url": rec.get("url"),
                "registration_url": rec.get("registrationUrl"),
                "all_day": bool(rec.get("allDay")) or len(str(rec.get("start") or "")) <= 10,
                "time_text": (rec.get("time") or "").strip() or None,
            }
            ev["language"] = stated_language(" ".join(x for x in (title, ev["description"]) if x))
            ev["dedup_key"] = dedup_key(title, start.astimezone(ZRH).date())
            ev["content_hash"] = content_hash(ev)
            out.append(ev)
        except Exception:                             # one broken record must not kill the run
            bad += 1
            log.exception("skipping unparsable record: %r", rec)
    if bad:
        log.warning("%d records skipped", bad)
    seen, uniq = set(), []
    for ev in out:
        if ev["dedup_key"] not in seen:
            seen.add(ev["dedup_key"])
            uniq.append(ev)
    return uniq
