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


def save_opinion(conn, key, description_en, opinion, source, content_hash):
    conn.execute("UPDATE events SET description_en = %s, opinion = %s, opinion_source = %s, "
                 "opinion_hash = %s WHERE dedup_key = %s",
                 (description_en, opinion, source, content_hash, key))


_JOIN = ("SELECT e.*, p.score, p.verdict, p.breakdown, p.alerted_at, p.digested_at "
         "FROM events e JOIN event_profile p ON p.dedup_key = e.dedup_key AND p.profile = %s ")


def upcoming(conn, days, profile):
    return conn.execute(
        _JOIN + "WHERE e.start_ts >= now() - interval '1 day' "
        "AND e.start_ts < now() + make_interval(days => %s) ORDER BY e.start_ts",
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


def unalerted_go(conn, profile, seen_within_days=None):
    """New GO events not yet announced. seen_within_days keeps a profile that was added later
    from announcing the whole backlog."""
    sql = _JOIN + "WHERE p.verdict = 'GO' AND p.alerted_at IS NULL AND e.start_ts >= now() "
    args = [profile]
    if seen_within_days is not None:
        sql += "AND e.first_seen >= now() - make_interval(days => %s) "
        args.append(seen_within_days)
    return conn.execute(sql + "ORDER BY e.start_ts", args).fetchall()


def mark(conn, column, keys, profile):
    assert column in ("alerted_at", "digested_at")
    if keys:
        conn.execute(f"UPDATE event_profile SET {column} = now() "
                     "WHERE profile = %s AND dedup_key = ANY(%s)", (profile, list(keys)))


def mark_all_go_alerted(conn, profile):
    conn.execute("UPDATE event_profile SET alerted_at = now() "
                 "WHERE profile = %s AND verdict = 'GO' AND alerted_at IS NULL", (profile,))


def log_run(conn, mode, **kw):
    conn.execute("INSERT INTO runs (mode, fetched, new_events, changed, llm_calls, sent, error) "
                 "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                 (mode, kw.get("fetched"), kw.get("new"), kw.get("changed"),
                  kw.get("llm_calls"), kw.get("sent"), kw.get("error")))
