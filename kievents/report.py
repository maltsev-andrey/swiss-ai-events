"""Telegram output. HTML parse mode, messages split at 4096 chars.

Two audiences, two formats:
  personal  private chat: GO / MAYBE / SKIP with the reader's budget, travel and clash notes. No emojis.
  public    channel: technical relevance only, grouped by topic. Emojis only as field markers
            (date, time, place, cost, link), at most five per event card.

Every fact shown comes from the source record. The key phrase is a verbatim quote from the
description, shown in bold inside it or on its own line."""
import html
import logging
import re
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from . import config, notes
from .normalize import price_range
from . import rubric as R

log = logging.getLogger("kievents.report")
ZRH = ZoneInfo("Europe/Zurich")
UTC = ZoneInfo("UTC")
TG_LIMIT = 4000
BRAND = "Swiss AI Events"
TAGLINE = "AI infrastructure, MLOps and platform engineering"


def _e(s):
    return html.escape(str(s or ""), quote=False)


def _link(url, text):
    return f'<a href="{html.escape(url)}">{_e(text)}</a>'


# ---------------------------------------------------------------- field helpers
def _cost_lines(ev):
    """Source wording in full, one tier group per line. Never truncated."""
    raw = (ev.get("cost_text") or "").strip()
    if raw and raw.lower() != "not listed":
        return [p.strip() for p in raw.split(";") if p.strip()]
    if ev.get("is_free"):
        return ["Free"]
    if ev.get("price_chf") is not None:
        return [f"from CHF {float(ev['price_chf']):.0f}"]
    return ["Price not listed"]


def _cost_short(ev):
    if ev.get("is_free"):
        return "Free"
    rng = price_range(ev.get("cost_text"))
    if rng and rng[1] > rng[0]:
        return f"CHF {rng[0]:.0f}-{rng[1]:.0f}"
    if ev.get("price_chf") is not None:
        return f"CHF {float(ev['price_chf']):.0f}"
    return "price not listed"


def _span(ev):
    s = ev["start_ts"].astimezone(ZRH)
    e = ev.get("end_ts")
    e = e.astimezone(ZRH) if e else None
    return s, e, bool(e and e.date() != s.date())


def _when(ev):
    s, e, multi = _span(ev)
    return f"{s:%d %b} - {e:%d %b %Y}" if multi else f"{s:%a %d %b %Y}"


def _time(ev):
    """Clock time, or None for all-day events and unknown times."""
    if ev.get("time_text"):
        return ev["time_text"]
    s, e, multi = _span(ev)
    if ev.get("all_day") or (s.hour == 0 and s.minute == 0):
        return None
    if e and not multi and (e.hour, e.minute) != (s.hour, s.minute):
        return f"{s:%H:%M} - {e:%H:%M}"
    return f"{s:%H:%M}"


def _place(ev):
    if ev.get("online") and not ev.get("city"):
        return "Online"
    return " · ".join(x for x in (ev.get("city"), ev.get("venue")) if x) or "Location to be announced"


def _where(ev):
    place = ev.get("city") or ("Online" if ev.get("online") else "Location TBA")
    return " | ".join(x for x in (place, ev.get("format")) if x)


def calendar_link(ev):
    """Google Calendar template link built from the stored fields."""
    s, e, _multi = _span(ev)
    if ev.get("all_day") or (s.hour == 0 and s.minute == 0 and not ev.get("time_text")):
        from datetime import timedelta
        last = (e or s).date() + timedelta(days=1)
        dates = f"{s:%Y%m%d}/{last:%Y%m%d}"
    else:
        end = e or s
        dates = f"{s.astimezone(UTC):%Y%m%dT%H%M%SZ}/{end.astimezone(UTC):%Y%m%dT%H%M%SZ}"
    details = ev.get("registration_url") or ev.get("url") or ""
    return ("https://calendar.google.com/calendar/render?action=TEMPLATE"
            f"&text={quote(ev['title'])}&dates={dates}"
            f"&location={quote(_place(ev))}&details={quote(details)}")


def _description(ev):
    """Description with the verbatim key phrase in bold, when it can be located."""
    desc = ev.get("description_en") or ev.get("description") or ""
    if len(desc) > 600:                                  # long university abstracts
        desc = desc[:600].rsplit(" ", 1)[0] + " ..."
    point = (ev.get("opinion") or "").rstrip(".")
    if point.endswith(".."):
        point = ""
    pos = desc.lower().find(point.lower()) if point else -1
    if desc and pos >= 0 and len(point) < len(desc) - 5:
        end = pos + len(point)
        return f"{_e(desc[:pos])}<b>{_e(desc[pos:end])}</b>{_e(desc[end:])}"
    return _e(desc)


def _translated(ev):
    return bool(ev.get("description_en")) and ev.get("description_en") != ev.get("description")


def _key_point(ev):
    """Key phrase for display. A translated phrase is labelled: only the original wording was verified."""
    if not ev.get("opinion"):
        return ""
    return ev["opinion"] + (" (translated)" if ev.get("opinion_original") else "")


# ---------------------------------------------------------------- personal (private chat)
def block(ev, full=True, compact=False):
    title = _e(ev["title"])
    if ev.get("url"):
        title = f'<a href="{html.escape(ev["url"])}">{title}</a>'
    when = _when(ev) + (f", {_time(ev)}" if _time(ev) else "")
    lines = [f"<b>{_e(when)}</b>  {title}", f"{_e(_where(ev))} | {_e('; '.join(_cost_lines(ev)))}"]
    if full:
        if compact:
            if ev.get("opinion"):
                lines.append(f"<i>Key point:</i> {_e(_key_point(ev))}")
        else:
            desc = _description(ev)
            if desc:
                lines.append(desc)
        extra = notes.build(ev, ev.get("breakdown") or {})
        if ev.get("language"):
            extra.insert(0, f"event language: {ev['language']}")
        if extra:
            lines.append(f"<i>Note:</i> {_e('; '.join(extra))}")
        if ev.get("registration_url") and not compact:
            lines.append(_link(ev["registration_url"], "Organiser page") + " | "
                         + _link(calendar_link(ev), "Add to calendar"))
    else:
        rule = (ev.get("breakdown") or {}).get("rule")
        if rule:
            lines[-1] += f" | {_e(rule)}"
    return "\n".join(lines)


def digest(events, today, new_keys=()):
    """Personal digest. events: dicts with the personal verdict, sorted by start."""
    notes.mark_clashes(events)
    go = [e for e in events if e["verdict"] == "GO"]
    maybe = [e for e in events if e["verdict"] == "MAYBE"]
    skip = [e for e in events if e["verdict"] == "SKIP"]
    today = today.astimezone(ZRH)
    head = (f"<b>{BRAND} | personal digest</b>\n{today:%d %b %Y} | "
            f"GO {len(go)} | MAYBE {len(maybe)} | SKIP {len(skip)} | new {len(new_keys)}")
    parts = [head]
    mark_new = 0 < len(new_keys) < len(go) + len(maybe)      # pointless when everything is new
    for label, group, compact in (("GO", go, False), ("MAYBE", maybe, True)):
        if group:
            parts.append(f"<b>=== {label} ===</b>")
            for ev in group:
                tag = "[NEW] " if mark_new and ev["dedup_key"] in new_keys else ""
                parts.append(tag + block(ev, compact=compact))
    if skip:
        reasons = {}
        for ev in skip:
            r = (ev.get("breakdown") or {}).get("rule") or "low overall score"
            reasons[r] = reasons.get(r, 0) + 1
        lines = [f"{n} x {_e(r)}" for r, n in sorted(reasons.items(), key=lambda kv: -kv[1])]
        parts.append(f"<b>=== SKIP ({len(skip)}) ===</b>\n" + "\n".join(lines))
    parts.append("Source: swissdataevents.ch. Check the organiser page before registering.")
    return chunk(parts)


def alert(events):
    notes.mark_clashes(events)
    return chunk([f"<b>{BRAND} | new GO event for you</b>"] + [block(e) for e in events])


# ---------------------------------------------------------------- public (channel)
def _hashtags(ev):
    tags = []
    city = "".join(ch for ch in (ev.get("city") or "") if ch.isalpha())
    if city:
        tags.append("#" + city.replace("ü", "u").replace("ä", "a").replace("ö", "o"))
    tag = (ev.get("breakdown") or {}).get("tag")
    if tag:
        tags.append(tag)
    if ev.get("format"):
        tags.append("#" + "".join(ch for ch in ev["format"] if ch.isalpha()))
    if ev.get("is_free"):
        tags.append("#Free")
    return " ".join(dict.fromkeys(tags))


def public_card(ev):
    """Full card for one event. Emojis: date, time, place, cost, links."""
    lines = [f"<b>{_e(ev['title'])}</b>", f"\U0001F4C5 {_e(_when(ev))}"]
    if _time(ev):
        lines.append(f"\U0001F550 {_e(_time(ev))}")
    place = _place(ev) + (f" · {ev['format']}" if ev.get("format") else "")
    lines.append(f"\U0001F4CD {_e(place)}")
    cost = _cost_lines(ev)
    lines.append(f"\U0001F39F {_e(cost[0])}")
    lines.extend(f"      {_e(c)}" for c in cost[1:])
    if ev.get("organiser"):
        lines.append(f"Organiser: {_e(ev['organiser'])}")
    if ev.get("language"):
        lines.append(f"Event language: {_e(ev['language'])}")
    desc = _description(ev)
    if desc:
        lines.append("")
        lines.append(desc)
        if ev.get("opinion_original"):
            lines.append(f"<i>Key point:</i> {_e(_key_point(ev))}")
        if _translated(ev):
            lines.append("<i>Machine translation of the original listing.</i>")
    extra = notes.build(ev, ev.get("breakdown") or {}, personal=False)
    if extra:
        lines.append(f"<i>Note:</i> {_e('; '.join(extra))}")
    links = []
    if ev.get("registration_url"):
        links.append(_link(ev["registration_url"], "Registration & details"))
    if ev.get("url"):
        links.append(_link(ev["url"], "Listing"))
    links.append(_link(calendar_link(ev), "Add to calendar"))
    lines.append("")
    lines.append("\U0001F517 " + " · ".join(links))
    tags = _hashtags(ev)
    if tags:
        lines.append(tags)
    return "\n".join(lines)


def _public_line(ev):
    s, e, multi = _span(ev)
    when = f"{s:%d %b}-{e:%d %b}" if multi else f"{s:%d %b}"
    place = ev.get("city") or ("Online" if ev.get("online") else "TBA")
    out = [f"<b>{_e(when)}</b> · {_e(place)} · {_e(_cost_short(ev))}",
           _link(ev.get("registration_url") or ev.get("url") or "", ev["title"])
           if (ev.get("registration_url") or ev.get("url")) else _e(ev["title"])]
    if ev.get("opinion"):
        out.append(_e(_key_point(ev)))
    return "\n".join(out)


def public_digest(events, today, analysed=None):
    """Channel digest: top picks grouped by topic, then a short list of further events.
    No verdict labels, no skip statistics, nothing about one reader's budget or location."""
    top = [e for e in events if e["verdict"] == "GO"]
    more = [e for e in events if e["verdict"] == "MAYBE"]
    today = today.astimezone(ZRH)
    listed, hidden = more[:25], max(0, len(more) - 25)
    head = [f"<b>{BRAND} | Weekly Digest</b>", TAGLINE, f"{today:%d %B %Y}"]
    stats = []
    if analysed:
        stats.append(f"{analysed} events analysed")
    stats.append(f"{len(top)} top picks")
    if listed:
        stats.append(f"{len(listed)} more")
    head.append(" · ".join(stats) + f" · next {config.PUBLIC_HORIZON_DAYS} days")
    parts = ["\n".join(head)]
    order = [c[0] for c in R.CATEGORIES] + [R.DEFAULT_CATEGORY[0]]
    groups = {}
    for ev in top:
        groups.setdefault((ev.get("breakdown") or {}).get("category") or R.DEFAULT_CATEGORY[0], []).append(ev)
    for name in sorted(groups, key=lambda n: order.index(n) if n in order else 99):
        parts.append(f"<b>{_e(name)}</b>")
        parts.extend(_public_line(ev) for ev in groups[name])
    if more:
        rows = ["<b>Also coming up</b>", ""]
        for ev in listed:
            s, _e2, _m = _span(ev)
            place = ev.get("city") or ("Online" if ev.get("online") else "TBA")
            target = ev.get("registration_url") or ev.get("url")
            name = _link(target, ev["title"]) if target else _e(ev["title"])
            rows.append(f"{s:%d %b} · {_e(place)} · {name}")
        if hidden:
            rows.append(f"and {hidden} further events on the source sites")
        parts.append("\n".join(rows))
    from .sources import LABELS
    used = list(dict.fromkeys(LABELS.get(e.get("source"), e.get("source")) for e in top + more if e.get("source")))
    parts.append("Collected automatically. Lines under the titles are quoted from the event listing; "
                 "lines marked (translated) are machine translations of such a quote. "
                 f"Sources: {', '.join(used) or 'swissdataevents.ch'}. "
                 "Check details with the organiser before registering.")
    return chunk(parts)


def gone_notice(events):
    """Private notice: events that were recommended and that their source no longer lists."""
    parts = [f"<b>{BRAND} | no longer listed</b>\nThese recommended events have disappeared from their "
             "source. They may be cancelled, moved or renamed. Check the organiser page."]
    for ev in events:
        target = ev.get("registration_url") or ev.get("url")
        name = _link(target, ev["title"]) if target else _e(ev["title"])
        parts.append(f"<b>{_e(_when(ev))}</b>  {name}\n{_e(_where(ev))}")
    return chunk(parts)


# ---------------------------------------------------------------- transport
def _split_lines(part):
    """Split one over-long part at line ends. Every line here is a self-contained piece of HTML,
    so a message never ends inside a tag."""
    pieces, cur = [], ""
    for line in part.split("\n"):
        if len(line) > TG_LIMIT:                         # pathological single line: drop markup, cut
            line = html.escape(html.unescape(re.sub(r"<[^>]+>", "", line)), quote=False)[:TG_LIMIT - 3] + "..."
        if cur and len(cur) + len(line) + 1 > TG_LIMIT:
            pieces.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line
    if cur:
        pieces.append(cur)
    return pieces


def chunk(parts):
    """Join parts into messages of at most TG_LIMIT characters. Parts are kept whole; a part
    longer than a message is split at line ends, never inside an entry."""
    out, cur = [], ""
    for part in parts:
        for p in ([part] if len(part) <= TG_LIMIT else _split_lines(part)):
            if cur and len(cur) + len(p) + 2 > TG_LIMIT:
                out.append(cur)
                cur = ""
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def send(chunks, chat_id):
    if not (config.TG_TOKEN and chat_id):
        raise RuntimeError("Telegram token or chat id not set")
    url = f"https://api.telegram.org/bot{config.TG_TOKEN}/sendMessage"
    for c in chunks:
        r = requests.post(url, timeout=30, json={
            "chat_id": chat_id, "text": c, "parse_mode": "HTML",
            "disable_web_page_preview": True})
        if not r.ok:
            raise RuntimeError(f"telegram {r.status_code}: {r.text[:300]}")
    return len(chunks)
