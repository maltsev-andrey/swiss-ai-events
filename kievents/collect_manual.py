"""Hand-maintained events for organisers that publish no feed (CSCS, hpc-ch, PASC).

File: /etc/ki-events/manual-events.json, a JSON list in the same shape as the swissdataevents
records (title, start, end, city, venue, format, cost, free, description, organiser, url,
registrationUrl). Every entry should cite the organiser's own page in url."""
import json
import os

from . import collect_sde, config

SOURCE = "manual"


def fetch():
    path = config.MANUAL_EVENTS_FILE
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def parse(payload, now=None):
    events = collect_sde.parse(payload, now=now)
    for ev in events:
        ev["source"] = SOURCE
    return events
