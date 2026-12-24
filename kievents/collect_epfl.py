"""Collector for EPFL Memento (memento.epfl.ch), the public events calendar of EPFL.

Documented REST API, no key needed: GET /api/v1/events/?format=json&limit=N, paginated by "next".
The default listing holds upcoming events. Each record carries the spoken languages, so this is
the one source where the event language is a confirmed field and not a guess."""
import html
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from . import config
from .normalize import content_hash, dedup_key

log = logging.getLogger("kievents.collect.epfl")
ZRH = ZoneInfo("Europe/Zurich")
SOURCE = "epfl-memento"
API = "https://memento.epfl.ch/api/v1"
SKIP_CATEGORIES = {"EXPO", "YOUTHSCIENCE", "SOUTE", "PROP"}      # exhibitions, youth, thesis defences, calls
MAX_PAGES = 15


def _get(url):
    r = requests.get(url, timeout=config.HTTP_TIMEOUT,
                     headers={"User-Agent": config.USER_AGENT, "Accept": "application/json"})
    r.raise_for_status()
    return r.json()


def fetch():
    """Return {"events": [...], "languages": {id: "English"}}."""
    events, url, pages = [], f"{API}/events/?format=json&limit=100", 0
    while url and pages < MAX_PAGES:
        page = _get(url)
        events.extend(page.get("results", []))
        url, pages = page.get("next"), pages + 1
    langs = {}
    try:
        data = _get(f"{API}/spoken_languages/?format=json")
        for row in data.get("results", data if isinstance(data, list) else []):
            langs[int(row["id"])] = row.get("en_label") or row.get("code")
    except Exception as exc:                       # language names are a bonus, never fatal
        log.warning("could not load spoken_languages: %s", exc)
    return {"events": events, "languages": langs}


def _text(value):
    """HTML fragment -> plain text."""
    t = re.sub(r"<\s*(br|/p|/li|/div)\s*/?>", " ", str(value or ""), flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\s+", " ", t).strip()


def _dt(date_s, time_s):
    if not date_s:
        return None
    try:
        return datetime.fromisoformat(f"{date_s}T{time_s or '00:00:00'}").replace(tzinfo=ZRH)
    except ValueError:
        return None


def _lang_ids(refs):
    out = []
    for ref in refs or []:
        m = re.search(r"spoken_languages/(\d+)", str(ref)) if not isinstance(ref, dict) else None
        if isinstance(ref, dict) and ref.get("id") is not None:
            out.append(int(ref["id"]))
        elif m:
            out.append(int(m.group(1)))
    return out


def parse(payload, now=None):
    langs = payload.get("languages") or {}
    out, bad, seen = [], 0, set()
    for rec in payload.get("events", []):
        try:
            if str(rec.get("canceled")) == "True" or str(rec.get("is_internal")) == "True":
                continue
            cat = rec.get("category") or {}
            if cat.get("code") in SKIP_CATEGORIES:
                continue
            title = _text(rec.get("title"))
            start = _dt(rec.get("start_date"), rec.get("start_time"))
            if not title or not start:
                bad += 1
                continue
            end = _dt(rec.get("end_date") or rec.get("start_date"), rec.get("end_time") or rec.get("start_time"))
            reg = (rec.get("registration") or {}).get("en_label")
            room = _text(rec.get("place_and_room"))
            online = bool(rec.get("url_online_room")) and not room
            names = [langs[i] for i in _lang_ids(rec.get("spoken_languages")) if i in langs]
            ev = {
                "source": SOURCE,
                "source_id": str(rec.get("id") or ""),
                "title": title,
                "start_ts": start,
                "end_ts": end,
                "city": None if online else "Lausanne",
                "region": "Vaud",
                "venue": f"EPFL, {room}" if room else ("EPFL" if not online else None),
                "online": online,
                "format": _text(cat.get("en_label")) or None,
                "topics": [k.strip() for k in str(rec.get("keywords") or "").split(",") if k.strip()],
                "organiser": _text(rec.get("organizer")) or "EPFL",
                "description": _text(rec.get("description"))[:2000] or None,
                "cost_text": reg,
                "is_free": reg == "Free",
                "price_chf": 0.0 if reg == "Free" else None,
                "url": rec.get("event_url"),
                "registration_url": rec.get("link_url") or rec.get("event_url"),
                "all_day": not rec.get("start_time"),
                "time_text": None,
                "language": " and ".join(dict.fromkeys(names)) or None,
            }
            ev["dedup_key"] = dedup_key(title, start.date())
            ev["content_hash"] = content_hash(ev)
            if ev["dedup_key"] not in seen:
                seen.add(ev["dedup_key"])
                out.append(ev)
        except Exception:
            bad += 1
            log.exception("skipping unparsable EPFL record id=%r", rec.get("id"))
    if bad:
        log.warning("%d EPFL records skipped", bad)
    return out
