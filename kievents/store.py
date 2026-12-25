"""Postgres access (psycopg 3). One connection per run.

events         one row per event (facts from the source, key phrase from the selector)
event_profile  one row per event and scoring profile (verdict, breakdown, sent markers)"""
import json

import psycopg
from psycopg.rows import dict_row

from . import config

COLS = ("dedup_key", "source", "source_id", "title", "start_ts", "end_ts", "city", "region", "venue",
        "online", "format", "topics", "organiser", "description", "cost_text", "is_free",
        "price_chf", "url", "registration_url", "all_day", "time_text", "language", "content_hash")
PROFILES = ("personal", "public")


def connect():
    if not config.DB_DSN:
        raise RuntimeError("KIEV_DB_DSN not set")
    return psycopg.connect(config.DB_DSN, row_factory=dict_row)


def upsert(conn, ev):
    """Return 'new', 'changed' or 'same'. Columns are refreshed in every case."""
    old = conn.execute("SELECT content_hash FROM events WHERE dedup_key = %s",
                       (ev["dedup_key"],)).fetchone()
    if old is None:
        conn.execute(
            f"INSERT INTO events ({', '.join(COLS)}) VALUES ({', '.join(['%s'] * len(COLS))})",
            [ev.get(c) for c in COLS])
        return "new"
    sets = ", ".join(f"{c} = %s" for c in COLS[1:])
    conn.execute(f"UPDATE events SET {sets}, last_seen = now() WHERE dedup_key = %s",
                 [ev.get(c) for c in COLS[1:]] + [ev["dedup_key"]])
    return "same" if old["content_hash"] == ev["content_hash"] else "changed"


def save_verdict(conn, key, profile, score, verdict, breakdown):
    conn.execute(
        "INSERT INTO event_profile (dedup_key, profile, score, verdict, breakdown) "
        "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (dedup_key, profile) DO UPDATE "
        "SET score = EXCLUDED.score, verdict = EXCLUDED.verdict, breakdown = EXCLUDED.breakdown",
        (key, profile, score, verdict, json.dumps(breakdown)))


def save_opinion(conn, key, description_en, opinion, source, content_hash, original=None):
    conn.execute("UPDATE events SET description_en = %s, opinion = %s, opinion_source = %s, "
                 "opinion_hash = %s, opinion_original = %s WHERE dedup_key = %s",
                 (description_en, opinion, source, content_hash, original, key))


def save_health(conn, report):
    """report: {source: status string}. last_ok moves only on success."""
    for source, status in report.items():
        ok = not str(status).startswith("FAILED")
        count = int(str(status).split()[0]) if ok and str(status).split()[0].isdigit() else None
        conn.execute(
            "INSERT INTO source_health (source, last_ok, last_run, last_count, last_error) "
            "VALUES (%s, CASE WHEN %s THEN now() END, now(), %s, %s) "
            "ON CONFLICT (source) DO UPDATE SET last_run = now(), "
            "last_ok = CASE WHEN %s THEN now() ELSE source_health.last_ok END, "
            "last_count = COALESCE(EXCLUDED.last_count, source_health.last_count), "
            "last_error = EXCLUDED.last_error",
            (source, ok, count, None if ok else str(status)[:200], ok))


# An event counts as listed while its source saw it within GRACE of that source's last good run.
# One missed daily run is tolerated; a source outage never hides anything, because last_ok
# does not move while the source fails.
_LISTED = ("AND e.last_seen >= COALESCE((SELECT h.last_ok FROM source_health h WHERE h.source = e.source), "
           "e.last_seen) - interval '36 hours' ")


def gone_go_events(conn, profile="personal"):
    """Future GO events that a healthy source no longer lists and that were not reported yet."""
    return conn.execute(
        _JOIN + "WHERE p.verdict = 'GO' AND e.start_ts >= now() AND e.gone_notified_at IS NULL "
        "AND e.last_seen < COALESCE((SELECT h.last_ok FROM source_health h WHERE h.source = e.source), "
        "e.last_seen) - interval '36 hours' ORDER BY e.start_ts", (profile,)).fetchall()


def mark_gone_notified(conn, keys):
    if keys:
        conn.execute("UPDATE events SET gone_notified_at = now() WHERE dedup_key = ANY(%s)", (list(keys),))


def health(conn):
    return conn.execute("SELECT * FROM source_health ORDER BY source").fetchall()


_JOIN = ("SELECT e.*, p.score, p.verdict, p.breakdown, p.alerted_at, p.digested_at "
         "FROM events e JOIN event_profile p ON p.dedup_key = e.dedup_key AND p.profile = %s ")


def upcoming(conn, days, profile):
    return conn.execute(
        _JOIN + "WHERE e.start_ts >= now() - interval '1 day' "
        "AND e.start_ts < now() + make_interval(days => %s) " + _LISTED + "ORDER BY e.start_ts",
        (profile, days)).fetchall()


def needs_opinion(conn, days, tag, lead_tag=None):
    """Events shown in at least one profile whose key phrase is missing, stale, a fallback,
    or written by another model or prompt version. Personal GO first."""
    return conn.execute(
        "SELECT e.* FROM events e WHERE e.start_ts >= now() "
        "AND e.start_ts < now() + make_interval(days => %s) "
        "AND EXISTS (SELECT 1 FROM event_profile p WHERE p.dedup_key = e.dedup_key "
        "            AND p.verdict IN ('GO','MAYBE')) "
        "AND (e.opinion IS NULL OR e.opinion_hash IS DISTINCT FROM e.content_hash "
        "     OR (e.opinion_source IS DISTINCT FROM %s AND e.opinion_source IS DISTINCT FROM %s)) "
        "ORDER BY EXISTS (SELECT 1 FROM event_profile p WHERE p.dedup_key = e.dedup_key "
        "                 AND p.profile = 'personal' AND p.verdict = 'GO') DESC, e.start_ts",
        (days, tag, lead_tag or tag)).fetchall()


def unalerted_go(conn, profile, within_days=None):
    """GO events not yet announced and still listed. within_days limits it to events starting
    inside the digest window, so each one is announced once, when it comes into view."""
    sql = _JOIN + "WHERE p.verdict = 'GO' AND p.alerted_at IS NULL AND e.start_ts >= now() " + _LISTED
    args = [profile]
    if within_days is not None:
        sql += "AND e.start_ts < now() + make_interval(days => %s) "
        args.append(within_days)
    return conn.execute(sql + "ORDER BY e.start_ts", args).fetchall()


def mark(conn, column, keys, profile):
    assert column in ("alerted_at", "digested_at")
    if keys:
        conn.execute(f"UPDATE event_profile SET {column} = now() "
                     "WHERE profile = %s AND dedup_key = ANY(%s)", (profile, list(keys)))


def log_run(conn, mode, **kw):
    conn.execute("INSERT INTO runs (mode, fetched, new_events, changed, llm_calls, sent, error) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                 (mode, kw.get("fetched"), kw.get("new"), kw.get("changed"),
                  kw.get("llm_calls"), kw.get("sent"), kw.get("error")))
