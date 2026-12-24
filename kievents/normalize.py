"""Pure helpers: dedup key, content hash, price parsing. No I/O."""
import hashlib
import re
import unicodedata

_DISCOUNT = re.compile(
    r"(?<!non-)(?<!non )\b(student|studierende|member|mitglied|npo|start-?up|reduced|"
    r"ermässigt|team|group|gruppe|alumni|staff|supporter)", re.I)
_FREE_START = re.compile(r"^\s*(free|kostenlos|gratis|gratuit)\b", re.I)
_NUM = r"(\d{1,3}(?:[',\u2019]\d{3})+|\d+)(?:\.\d{1,2})?"
_CHF_AMOUNT = re.compile(r"CHF\s*" + _NUM, re.I)
_BARE_LEAD = re.compile(r"^\s*" + _NUM)


def _slug(text):
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(19|20)\d{2}\b", " ", t)          # year tokens differ between aggregators
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def dedup_key(title, start_date):
    """Same event on two aggregators -> same key: ISO date + normalised title."""
    raw = f"{start_date.isoformat()}|{_slug(title)}"
    return hashlib.sha1(raw.encode()).hexdigest()


def content_hash(ev):
    fields = ("title", "start_ts", "end_ts", "city", "venue", "format", "cost_text", "description")
    raw = "|".join(str(ev.get(f) or "") for f in fields)
    return hashlib.sha1(raw.encode()).hexdigest()


def _to_number(s):
    return float(re.sub(r"[',\u2019]", "", s))


def parse_price(cost_text, free_flag=None):
    """Return (is_free, price_chf or None).

    price_chf is the lowest regular price: tiers marked student/member/team etc. are
    ignored unless nothing else is left. None means the source gives no CHF figure.
    """
    text = (cost_text or "").strip()
    if free_flag is True or (free_flag is None and _FREE_START.match(text)):
        return True, 0.0
    if not text or "chf" not in text.lower():
        return False, None

    amounts = []                                      # (value, start, end)
    for m in _CHF_AMOUNT.finditer(text):
        amounts.append((_to_number(m.group(1)), m.start(), m.end()))
    pos = 0
    for seg in text.split("/"):                       # "CHF 301 early bird / 360 standard"
        m = _BARE_LEAD.match(seg)
        if m and "chf" not in seg.lower():
            amounts.append((_to_number(m.group(1)), pos + m.start(1), pos + m.end()))
        pos += len(seg) + 1
    if not amounts:
        return False, None
    amounts.sort(key=lambda a: a[1])

    regular, every = [], []
    for i, (val, _s, e) in enumerate(amounts):
        nxt = amounts[i + 1][1] if i + 1 < len(amounts) else len(text)
        tail = re.split(r"[/;(]", text[e:nxt])[0]
        every.append(val)
        if not _DISCOUNT.search(tail):
            regular.append(val)
    return False, min(regular or every)


_LANG = r"(german|english|french|italian)"
_LANG_PATTERNS = [
    re.compile(r"\b(?:held|run|conducted|taught|presented|delivered|given)\s+in\s+" + _LANG + r"(?:\s+and\s+" + _LANG + r")?\b", re.I),
    re.compile(r"\b" + _LANG + r"[- ]language\b", re.I),
    re.compile(r"\bin\s+" + _LANG + r"\s+and\s+" + _LANG + r"\b", re.I),
    re.compile(r"\b(?:talks?|sessions?|workshop|course|webinar)\s+(?:is|are)\s+in\s+" + _LANG + r"\b", re.I),
]


def stated_language(text):
    """Event language, only when the source text says it outright ("held in German",
    "French-language"). The language the description is written in proves nothing, so it is
    never used. Returns e.g. "German", "German and English", or None."""
    for pat in _LANG_PATTERNS:
        m = pat.search(text or "")
        if m:
            langs = [g.capitalize() for g in m.groups() if g]
            return " and ".join(dict.fromkeys(langs))
    return None


_EDGE = r"(?:and|or|plus|with|then|followed by|including|as well as|the|a|an|of|to|in|on|for|at|by)"
_LEAD = re.compile(r"^(?:" + _EDGE + r")\s+", re.I)
_TRAIL = re.compile(r"[\s,;:\u2014\u2013-]+(?:" + _EDGE + r")$", re.I)


def polish(phrase):
    """Trim dangling connectors from the ends of a quoted phrase ("Plus hands-on labs, an
    exhibition floor and." -> "Hands-on labs, an exhibition floor."). Only the edges are cut,
    so the result is still a verbatim run of words from the source."""
    p = re.sub(r"\s+", " ", phrase or "").strip(" .,;:-\u2014\u2013\"")
    for _ in range(3):
        q = _TRAIL.sub("", _LEAD.sub("", p)).strip(" .,;:-\u2014\u2013")
        if q == p:
            break
        p = q
    return (p[:1].upper() + p[1:] + ".") if p else ""


def price_range(cost_text):
    """(low, high) over the regular CHF prices in the text, or None. Discount tiers are ignored."""
    text = (cost_text or "").strip()
    if "chf" not in text.lower():
        return None
    found = [(_to_number(m.group(1)), m.end()) for m in _CHF_AMOUNT.finditer(text)]
    regular = []
    for i, (val, end) in enumerate(found):
        nxt = text.find("CHF", end)
        tail = re.split(r"[/;(]", text[end:nxt if nxt > 0 else len(text)])[0]
        if not _DISCOUNT.search(tail):
            regular.append(val)
    vals = regular or [v for v, _ in found]
    return (min(vals), max(vals)) if vals else None
