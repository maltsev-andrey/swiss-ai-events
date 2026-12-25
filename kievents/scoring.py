"""Deterministic verdict. The LLM never decides GO/MAYBE/SKIP, it only words the opinion."""
import json
import os
import re

from . import rubric as R


def _hits(text, words):
    return [w for w in words if re.search(r"(?<![a-zäöü])" + re.escape(w), text)]


def _text(ev):
    parts = [ev.get("title"), ev.get("description"), " ".join(ev.get("topics") or []),
             ev.get("organiser"), ev.get("format")]
    return " ".join(p for p in parts if p).lower().replace("-", " ").replace("\u2011", " ")


def _headline(ev):
    """Title, topics and organiser. Negative keywords are judged here only: in a full description
    "policy" may be a reinforcement-learning policy and "lunch" an agenda item."""
    parts = [ev.get("title"), " ".join(ev.get("topics") or []), ev.get("organiser")]
    return " ".join(p for p in parts if p).lower().replace("-", " ").replace("\u2011", " ")


def _location(ev):
    place = " ".join(p for p in (ev.get("city"), ev.get("venue")) if p).lower()
    if not place:
        place = (ev.get("region") or "").lower()
    if any(c in place for c in R.ZH):
        return "zh", R.LOC_ZH
    if any(c in place for c in R.NEAR):
        return "near", R.LOC_NEAR
    if ev.get("online"):
        return "online", R.LOC_ONLINE
    return "far", R.LOC_FAR


def category(core, good):
    best, best_w = R.DEFAULT_CATEGORY, 0
    for name, tag, words in R.CATEGORIES:
        w = sum(R.TOPIC_CORE for k in core if k in words) + sum(R.TOPIC_GOOD for k in good if k in words)
        if w > best_w:
            best, best_w = (name, tag), w
    return best


def score(ev, profile="personal"):
    """Return (score, verdict, breakdown). breakdown is JSON-serialisable and explains the verdict.

    personal: topic + cost + location + format, with the budget and travel rules.
    public:   topic + format only. Price and distance are the reader's own business."""
    text = _text(ev)
    core, neg = _hits(text, R.CORE), _hits(_headline(ev), R.NEG)
    good = [g for g in _hits(text, R.GOOD) if not any(g in c for c in core)]   # no double count
    topic = min(R.TOPIC_CAP, len(core) * R.TOPIC_CORE + len(good) * R.TOPIC_GOOD) + len(neg) * R.TOPIC_NEG

    price = ev.get("price_chf")
    price = float(price) if price is not None else None
    if ev.get("is_free"):
        cost, cost_note = R.COST_FREE, "free"
    elif price is None:
        cost, cost_note = R.COST_UNKNOWN, "price not listed"
    elif price <= R.PRICE_LOW:
        cost, cost_note = R.COST_LOW, f"CHF {price:.0f}"
    elif price <= R.PRICE_CEILING:
        cost, cost_note = R.COST_MID, f"CHF {price:.0f}"
    else:
        cost, cost_note = 0, f"CHF {price:.0f}"

    loc, loc_pts = _location(ev)
    fmt = (ev.get("format") or "").lower()
    fmt_pts = next((p for k, p in R.FORMAT.items() if k in fmt), R.FORMAT_DEFAULT)

    cat_name, cat_tag = category(core, good)
    if ev.get("source") in R.STRICT_SOURCES and not core:
        topic = min(topic, R.MIN_TOPIC - 1)          # forces SKIP in both profiles below
    if profile == "public":
        total = topic + fmt_pts
        if topic < R.MIN_TOPIC:
            verdict, rule = "SKIP", "no match with the engineering profile"
        elif core and total >= R.PUBLIC_GO_AT:
            verdict, rule = "GO", None
        elif topic >= R.PUBLIC_MAYBE_MIN_TOPIC:
            verdict, rule = "MAYBE", None
        else:
            verdict, rule = "SKIP", "weak topic match"
        return total, verdict, {"topic": topic, "format": fmt_pts, "matched": core + good, "against": neg,
                                "cost_note": cost_note, "where": loc, "rule": rule,
                                "category": cat_name, "tag": cat_tag}

    total = topic + cost + loc_pts + fmt_pts
    verdict = "GO" if total >= R.GO_AT else "MAYBE" if total >= R.MAYBE_AT else "SKIP"

    rule = None
    if price is not None and price > R.PRICE_CEILING:
        verdict, rule = "SKIP", f"above the CHF {R.PRICE_CEILING} ceiling"
    elif topic < R.MIN_TOPIC:
        verdict, rule = "SKIP", "no match with the engineering profile"
    elif price is not None and price > R.PRICE_LOW and topic < R.MID_BAND_MIN_TOPIC:
        verdict, rule = "SKIP", "paid event with a weak topic match"
    elif loc == "far" and not (topic >= R.FAR_MIN_TOPIC and "conference" in fmt):
        verdict, rule = "SKIP", "travel not justified by the content"
    elif topic < R.MAYBE_MIN_TOPIC:
        verdict, rule = "SKIP", "weak topic match"
    elif verdict == "SKIP":
        rule = "low overall score"
    elif verdict == "GO" and loc == "far":
        verdict, rule = "MAYBE", "strong content, but a travel day"
    elif verdict == "GO" and not core and topic < R.GO_MIN_TOPIC:
        verdict, rule = "MAYBE", "relevant, but no core infrastructure topic"

    breakdown = {"topic": topic, "cost": cost, "location": loc_pts, "format": fmt_pts,
                 "matched": core + good, "against": neg, "cost_note": cost_note,
                 "where": loc, "rule": rule, "category": cat_name, "tag": cat_tag}
    return total, verdict, breakdown


def load_overrides(path):
    """Optional manual decisions: {"genai zürich": {"verdict": "GO", "note": "..."}}.
    Key is a lowercase substring of the title."""
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return {k.lower(): v for k, v in json.load(fh).items()}


def apply_override(ev, verdict, breakdown, overrides):
    title = (ev.get("title") or "").lower()
    for key, o in overrides.items():
        if key in title and o.get("verdict") in ("GO", "MAYBE", "SKIP"):
            breakdown = dict(breakdown, rule="manual override", note=o.get("note"))
            return o["verdict"], breakdown
    return verdict, breakdown
