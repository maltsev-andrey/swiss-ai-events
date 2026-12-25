"""Source registry. Order matters: when two sources list the same event (same date and
normalised title), the first one wins. One failing source never stops a run."""
import logging

from . import collect_epfl, collect_manual, collect_sde

log = logging.getLogger("kievents.sources")
COLLECTORS = [collect_sde, collect_manual, collect_epfl]
LABELS = {"swissdataevents": "swissdataevents.ch", "epfl-memento": "memento.epfl.ch",
          "manual": "organiser pages"}


def collect_all(now=None):
    """Return (events, report) where report maps source -> count or error text."""
    events, seen, report = [], set(), {}
    for mod in COLLECTORS:
        try:
            batch = mod.parse(mod.fetch(), now=now)
        except Exception as exc:
            log.error("source %s failed: %s", mod.SOURCE, exc)
            report[mod.SOURCE] = f"FAILED: {str(exc)[:120]}"
            continue
        if not batch and mod.SOURCE != collect_manual.SOURCE:
            # an empty feed is an outage, not "every event was cancelled"
            log.error("source %s returned no events", mod.SOURCE)
            report[mod.SOURCE] = "FAILED: empty result"
            continue
        kept = 0
        for ev in batch:
            if ev["dedup_key"] not in seen:
                seen.add(ev["dedup_key"])
                events.append(ev)
                kept += 1
        report[mod.SOURCE] = f"{kept} kept of {len(batch)}"
    return events, report


def is_ok(status):
    return not str(status).startswith("FAILED")
