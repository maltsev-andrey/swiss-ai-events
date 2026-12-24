"""Practical notes for an event, derived by code from the record. No LLM involved, so nothing
here can be invented: every note is traceable to a field of the event."""
import re
from datetime import date, datetime

VENDORS = ["netapp", "red hat", "google", "gdg", "databricks", "azure", "microsoft", "snowflake",
           "aws", "amazon", "ibm", "oracle", "nvidia", "vmware", "sap"]
_TBA = re.compile(r"to be announced|\btba\b|still to be|not yet announced|announced later|opens later", re.I)
_DEADLINE = re.compile(r"registration (?:by|closes|until) ([0-9]{1,2} \w+(?: \d{4})?)", re.I)
_EARLY = re.compile(r"early[ -]bird[^,;/)]*?(?:to|until|ends) ([0-9]{1,2} \w+(?: \d{4})?)", re.I)


def _deadline_note(text, today):
    try:
        d = datetime.strptime(text.strip(), "%d %B %Y").date()
    except ValueError:
        return f"register by {text}"
    return f"registration closed on {text}" if d < today else f"register by {text}"


_YEAR = re.compile(r"(?<!\d)(20\d{2})(?!\d)")


def date_mismatch(ev):
    """True when an event link carries a year that is not the event's year. Organisers often
    reuse old URLs, so this is a prompt to verify, not proof of a wrong date."""
    if not ev.get("start_ts"):
        return False
    years = {ev["start_ts"].year, (ev.get("end_ts") or ev["start_ts"]).year}
    for link in (ev.get("url"), ev.get("registration_url")):
        found = {int(y) for y in _YEAR.findall(link or "")}
        if found and not (found & years) and all(abs(y - min(years)) <= 2 for y in found):
            return True
    return False


def build(ev, breakdown, today=None, personal=True):
    """personal=False drops everything tied to one reader: budget and travel rules,
    override notes, clashes with his other picks."""
    today = today or date.today()
    cost = (ev.get("cost_text") or "")
    desc = (ev.get("description") or "")
    head = " ".join(x for x in (ev.get("title"), ev.get("organiser")) if x).lower()
    out = []

    rule = breakdown.get("rule")
    if personal:
        if rule and rule != "manual override":
            out.append(rule)
        elif rule == "manual override" and breakdown.get("note"):
            out.append(breakdown["note"])
        if breakdown.get("clash"):
            out.append(f"same day as {breakdown['clash']}")
    if date_mismatch(ev):
        out.append("the event link carries a different year, verify the date with the organiser")

    if "approval" in cost.lower():
        out.append("registration needs host approval")
    if "limited" in cost.lower() or re.search(r"capped at|limited places", desc, re.I):
        out.append("limited places, register early")
    m = _DEADLINE.search(cost) or _DEADLINE.search(desc)
    if m:
        out.append(_deadline_note(m.group(1), today))
    m = _EARLY.search(cost)
    if m:
        out.append(f"early-bird price until {m.group(1)}")
    if not ev.get("is_free") and ev.get("price_chf") is None:
        out.append("price not published")
    if _TBA.search(desc) or _TBA.search(ev.get("venue") or ""):
        out.append("agenda or venue not final")
    if any(re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", head) for v in VENDORS):
        out.append("vendor event, expect product focus")
    if personal and breakdown.get("where") == "far" and "travel" not in " ".join(out):
        out.append("travel day")
    return out


def mark_clashes(events):
    """Add breakdown['clash'] to GO events whose dates overlap another GO event."""
    go = [e for e in events if e.get("verdict") == "GO"]
    for e in go:
        e["breakdown"].pop("clash", None)
        s1, e1 = e["start_ts"].date(), (e.get("end_ts") or e["start_ts"]).date()
        for o in go:
            if o is e:
                continue
            s2, e2 = o["start_ts"].date(), (o.get("end_ts") or o["start_ts"]).date()
            if s1 <= e2 and s2 <= e1 and (e2 - s2).days <= 3 and (e1 - s1).days <= 3:
                e["breakdown"]["clash"] = o["title"]
                break
