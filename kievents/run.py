"""Entry point.

  python -m kievents.run dry-run [--profile personal|public] [--file F] [--llm] [--skipped]
                                      no DB, no Telegram: fetch, score, print
  python -m kievents.run takes        collect, score both profiles, (re)select key phrases, send nothing
  python -m kievents.run show [--profile personal|public]
                                      print the stored digest as it would be sent, send nothing
  python -m kievents.run daily  [--only personal|public]   alerts for new GO events
  python -m kievents.run weekly [--only personal|public]   weekly digests
  python -m kievents.run check [--send]                    preflight: env, DB, gateway, Telegram
  python -m kievents.run chatid                            list private chats that wrote to the bot

personal goes to KIEV_TG_PRIVATE_CHAT_ID, public to KIEV_TG_PUBLIC_CHAT_ID.
"""
import argparse
import html
import logging
import re
import sys
import json
from datetime import datetime, timedelta, timezone

from . import collect_sde, config, expert, notes, report, scoring, sources

log = logging.getLogger("kievents")
PROFILES = ("personal", "public")


def _plain(chunk):
    text = re.sub(r'<a href="([^"]+)">([^<]*)</a>', r"\2", chunk)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _load(path):
    if path:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return collect_sde.fetch()


def _overrides(profile):
    return scoring.load_overrides(config.OVERRIDES_FILE if profile == "personal"
                                  else config.PUBLIC_OVERRIDES_FILE)


def score_profile(events, profile):
    """Return {dedup_key: (score, verdict, breakdown)} for one profile."""
    ov, out = _overrides(profile), {}
    for ev in events:
        total, verdict, b = scoring.score(ev, profile)
        verdict, b = scoring.apply_override(ev, verdict, b, ov)
        out[ev["dedup_key"]] = (total, verdict, b)
    return out


def _with(events, scored):
    rows = []
    for ev in events:
        total, verdict, b = scored[ev["dedup_key"]]
        rows.append(dict(ev, score=total, verdict=verdict, breakdown=b))
    return sorted(rows, key=lambda e: e["start_ts"])


def _render(rows, profile, now, analysed=None):
    if profile == "public":
        return report.public_digest(rows, now, analysed)
    return report.digest(rows, now)


def _missing(*names):
    return [n for n in names if not getattr(config, n.replace("KIEV_", ""))]


# ---------------------------------------------------------------- read-only modes
def dry_run(args):
    if args.llm:
        miss = _missing("KIEV_LLM_URL", "KIEV_LLM_KEY")
        if miss:
            sys.exit("dry-run --llm: " + ", ".join(miss) + " not set in this shell. "
                     "Load the env file first:  set -a; . /etc/ki-events/env; set +a")
    now = datetime.now(timezone.utc)
    days = config.PUBLIC_HORIZON_DAYS if args.profile == "public" else config.HORIZON_DAYS
    if args.file:
        events = collect_sde.parse(_load(args.file))
    else:
        events, src_report = sources.collect_all()
        log.info("sources: %s", src_report)
    analysed = len(events)
    events = [e for e in events if now - timedelta(days=1) <= e["start_ts"] <= now + timedelta(days=days)]
    rows = _with(events, score_profile(events, args.profile))
    calls = failed = 0
    for ev in rows:
        if ev["verdict"] == "SKIP":
            continue
        if args.llm and calls < config.LLM_MAX_CALLS:
            ev["description_en"], ev["opinion"], src, ev["opinion_original"] = expert.write(
                ev, ev["verdict"], ev["breakdown"])
            calls += 1
            failed += not src.startswith("llm:")
        else:
            ev["opinion"] = expert.template_opinion(ev["verdict"], ev["breakdown"], ev)
    for c in _render(rows, args.profile, now, analysed):
        print(_plain(c), end="\n\n")
    if args.profile == "public" and args.cards:
        print("=== sample cards ===\n")
        for ev in [r for r in rows if r["verdict"] == "GO"][:args.cards]:
            print(_plain(report.public_card(ev)), end="\n\n----\n\n")
    if args.skipped:
        print("=== SKIP, full list ===")
        for ev in rows:
            if ev["verdict"] == "SKIP":
                print(_plain(report.block(ev, full=False)), end="\n\n")
    log.info("dry-run %s: %d events in window, %d LLM calls, %d fell back to the description lead",
             args.profile, len(rows), calls, failed)


def show(args):
    from . import store
    days = config.PUBLIC_HORIZON_DAYS if args.profile == "public" else config.HORIZON_DAYS
    with store.connect() as conn:
        rows = store.upcoming(conn, days, args.profile)
        total = conn.execute("SELECT count(*) AS n FROM events WHERE start_ts >= now()").fetchone()["n"]
    for c in _render(rows, args.profile, datetime.now(timezone.utc), total):
        print(_plain(c), end="\n\n")
    if args.profile == "public" and args.cards:
        print("=== sample cards ===\n")
        for ev in [r for r in rows if r["verdict"] == "GO"][:args.cards]:
            print(_plain(report.public_card(ev)), end="\n\n----\n\n")
    by = {}
    for r in rows:
        if r["verdict"] != "SKIP":
            by[r["opinion_source"]] = by.get(r["opinion_source"], 0) + 1
    log.info("%s: key phrases by source: %s", args.profile, by)


def chatid(_args):
    import requests
    if not config.TG_TOKEN:
        sys.exit("KIEV_TG_TOKEN not set")
    r = requests.get(f"https://api.telegram.org/bot{config.TG_TOKEN}/getUpdates", timeout=30).json()
    seen = {}
    for upd in r.get("result", []):
        chat = (upd.get("message") or {}).get("chat") or {}
        if chat.get("type") == "private":
            seen[chat["id"]] = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
    if not seen:
        print("No private chat found. Open the bot in Telegram, press Start (or send any message), "
              "then run this again.")
    for cid, name in seen.items():
        print(f"KIEV_TG_PRIVATE_CHAT_ID={cid}    # {name}")


def check(args):
    """Preflight: say exactly which part of the setup is missing or broken. Prints no secrets."""
    import requests
    ok = True

    def line(name, good, detail=""):
        nonlocal ok
        ok = ok and good
        print(f"[{'OK' if good else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))

    miss = _missing("KIEV_DB_DSN", "KIEV_LLM_URL", "KIEV_LLM_KEY", "KIEV_TG_TOKEN",
                    "KIEV_TG_PUBLIC_CHAT_ID", "KIEV_TG_PRIVATE_CHAT_ID")
    line("environment", not miss, "missing " + ", ".join(miss) if miss else "all variables set")

    if config.DB_DSN:
        try:
            from . import store
            with store.connect() as conn:
                n = conn.execute("SELECT count(*) AS n FROM events").fetchone()["n"]
                p = conn.execute("SELECT profile, count(*) AS n FROM event_profile GROUP BY 1").fetchall()
                try:
                    sources_health = store.health(conn)
                except Exception as exc:                 # table missing: schema not migrated
                    conn.rollback()
                    sources_health = exc
            line("database", True, f"{n} events; profiles " + (", ".join(f"{r['profile']} {r['n']}" for r in p) or "empty"))
            if isinstance(sources_health, Exception):
                line("schema", False, "source_health table missing, re-run db/schema.sql")
            elif not sources_health:
                line("source health", True, "no run recorded yet, run 'takes' once")
            else:
                now = datetime.now(timezone.utc)
                for h in sources_health:
                    age = (now - h["last_ok"]).total_seconds() / 3600 if h["last_ok"] else None
                    good = age is not None and age < 48
                    line(f"source {h['source']}", good,
                         (f"last good run {age:.0f} h ago, {h['last_count']} events" if age is not None else "never succeeded")
                         + (f"; last error: {h['last_error']}" if h["last_error"] else ""))
        except Exception as exc:
            line("database", False, str(exc).splitlines()[0][:160] + " (re-run db/schema.sql?)")

    if config.LLM_URL and config.LLM_KEY:
        try:
            r = requests.post(config.LLM_URL.rstrip("/") + "/v1/chat/completions", timeout=config.LLM_TIMEOUT,
                              headers={"Authorization": f"Bearer {config.LLM_KEY}"},
                              json={"model": config.LLM_MODEL, "max_tokens": 5,
                                    "messages": [{"role": "user", "content": "Reply with: ok"}]})
            r.raise_for_status()
            line("llm gateway", True, f"{config.LLM_MODEL} answered")
        except Exception as exc:
            line("llm gateway", False, str(exc)[:160])

    if config.TG_TOKEN:
        api = f"https://api.telegram.org/bot{config.TG_TOKEN}"
        try:
            me = requests.get(api + "/getMe", timeout=30).json()
            line("telegram bot", bool(me.get("ok")), me.get("result", {}).get("username") or me.get("description", ""))
            for label, cid in (("public", config.TG_PUBLIC_CHAT_ID), ("private", config.TG_PRIVATE_CHAT_ID)):
                if not cid:
                    continue
                chat = requests.get(api + "/getChat", params={"chat_id": cid}, timeout=30).json()
                res = chat.get("result", {})
                line(f"telegram {label} chat", bool(chat.get("ok")),
                     res.get("title") or res.get("first_name") or chat.get("description", ""))
                if args.send and chat.get("ok"):
                    report.send([f"<b>{report.BRAND}</b>\nki-events check: test message to the {label} chat."], cid)
                    line(f"telegram {label} send", True, "test message posted")
        except Exception as exc:
            line("telegram", False, str(exc).replace(config.TG_TOKEN, "<token>")[:160])
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- pipeline
def _targets(args):
    want = PROFILES if not args.only else (args.only,)
    out = []
    for p in want:
        cid = config.TG_PRIVATE_CHAT_ID if p == "personal" else config.TG_PUBLIC_CHAT_ID
        if cid:
            out.append((p, cid))
        else:
            log.warning("%s chat id not set, nothing will be sent for this profile", p)
    return out


def pipeline(args):
    from . import store
    mode = args.mode
    stats = {"fetched": 0, "new": 0, "changed": 0, "llm_calls": 0, "llm_failed": 0, "sent": 0}
    now = datetime.now(timezone.utc)
    with store.connect() as conn:
        try:
            events, src_report = sources.collect_all()
            log.info("sources: %s", src_report)
            store.save_health(conn, src_report)
            conn.commit()
            if not events:
                raise RuntimeError(f"no events from any source: {src_report}")
            stats["fetched"] = len(events)
            scored = {p: score_profile(events, p) for p in PROFILES}
            for ev in events:
                state = store.upsert(conn, ev)
                for p in PROFILES:
                    total, verdict, b = scored[p][ev["dedup_key"]]
                    store.save_verdict(conn, ev["dedup_key"], p, total, verdict, b)
                stats["new"] += state == "new"
                stats["changed"] += state == "changed"
            conn.commit()

            for row in store.needs_opinion(conn, config.HORIZON_DAYS, expert.source_tag(), expert.lead_tag())[:config.LLM_MAX_CALLS]:
                desc, op, src, original = expert.write(row, None, {})
                store.save_opinion(conn, row["dedup_key"], desc, op, src, row["content_hash"], original)
                stats["llm_calls"] += 1
                stats["llm_failed"] += not src.startswith("llm:")
                conn.commit()                  # keep finished phrases if a later call fails

            for profile, chat_id in ([] if mode == "takes" else _targets(args)):
                if mode == "weekly":
                    days = config.PUBLIC_HORIZON_DAYS if profile == "public" else config.HORIZON_DAYS
                    rows = store.upcoming(conn, days, profile)
                    if profile == "public":
                        chunks = report.public_digest(rows, now, len(events))
                    else:
                        unseen = {r["dedup_key"] for r in rows if r["digested_at"] is None}
                        chunks = report.digest(rows, now, unseen)
                    stats["sent"] += report.send(chunks, chat_id)
                    store.mark(conn, "digested_at", [r["dedup_key"] for r in rows], profile)
                    # only what was actually published counts as announced
                    store.mark(conn, "alerted_at", [r["dedup_key"] for r in rows if r["verdict"] == "GO"], profile)
                elif profile == "public":      # daily: one card per newly listed top pick
                    fresh = store.unalerted_go(conn, profile, within_days=config.PUBLIC_HORIZON_DAYS)
                    fresh = fresh[:config.PUBLIC_ALERTS_PER_RUN]
                    for ev in fresh:
                        stats["sent"] += report.send(report.chunk([report.public_card(ev)]), chat_id)
                        store.mark(conn, "alerted_at", [ev["dedup_key"]], profile)
                        conn.commit()
                else:                          # daily, personal
                    fresh = store.unalerted_go(conn, profile, within_days=config.HORIZON_DAYS)
                    if fresh:
                        stats["sent"] += report.send(report.alert(fresh), chat_id)
                        store.mark(conn, "alerted_at", [r["dedup_key"] for r in fresh], profile)
                conn.commit()
            if mode != "takes" and config.TG_PRIVATE_CHAT_ID and args.only != "public":
                gone = store.gone_go_events(conn)
                if gone:
                    stats["sent"] += report.send(report.gone_notice(gone), config.TG_PRIVATE_CHAT_ID)
                    store.mark_gone_notified(conn, [r["dedup_key"] for r in gone])
                    conn.commit()
            store.log_run(conn, mode, **stats)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            store.log_run(conn, mode, error=repr(exc)[:500], **stats)
            conn.commit()
            raise
    log.info("%s done: %s", mode, stats)


def main(argv=None):
    p = argparse.ArgumentParser(prog="kievents")
    p.add_argument("mode", choices=["dry-run", "takes", "show", "daily", "weekly", "check", "chatid"])
    p.add_argument("--profile", choices=PROFILES, default="personal", help="dry-run, show: which view to print")
    p.add_argument("--only", choices=PROFILES, help="daily, weekly: send for one profile only")
    p.add_argument("--file", help="dry-run: read events JSON from a local file")
    p.add_argument("--llm", action="store_true", help="dry-run: call the gateway for key phrases")
    p.add_argument("--cards", type=int, default=0, help="dry-run/show --profile public: also print N full cards")
    p.add_argument("--send", action="store_true", help="check: also post a test message to each chat")
    p.add_argument("--skipped", action="store_true", help="dry-run: also list every SKIP event with its reason")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    {"check": check, "show": show, "chatid": chatid, "dry-run": dry_run}.get(args.mode, pipeline)(args)


if __name__ == "__main__":
    main()
