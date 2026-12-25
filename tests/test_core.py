import json
from datetime import date, datetime, timezone
from pathlib import Path

from kievents import collect_sde, expert, report, scoring
from kievents.normalize import dedup_key, parse_price

FIX = json.loads((Path(__file__).parent / "fixture_events.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def test_parse_price():
    assert parse_price("Free (registration)") == (True, 0.0)
    assert parse_price("Not listed") == (False, None)
    assert parse_price("From CHF 350") == (False, 350.0)
    assert parse_price("CHF 890 (623 per person for teams of five+)") == (False, 890.0)
    assert parse_price("CHF 301 early bird / 360 standard / 166 student") == (False, 301.0)
    assert parse_price("CHF 180 members / 250 non-members / 60 students") == (False, 250.0)
    assert parse_price("CHF 50 early bird to 31 Dec 2026, then CHF 150") == (False, 50.0)
    assert parse_price("CHF 1,200 standard / 960 early bird to 31 Dec 2026 / 600 NPO / 490 start-ups") == (False, 960.0)
    assert parse_price("CHF 129 student to CHF 749 investor") == (False, 749.0)
    assert parse_price("CHF 1,200 (1,533 with reception; free for WEF badge holders)") == (False, 1200.0)
    assert parse_price("CHF 4'000 (10% off for ETH staff/alumni)") == (False, 4000.0)


def test_dedup_key_ignores_year_and_spelling():
    d = date(2027, 2, 24)
    assert dedup_key("GenAI Zürich 2027", d) == dedup_key("Genai Zurich", d)
    assert dedup_key("GenAI Zürich 2027", d) != dedup_key("GenAI Zürich 2027", date(2027, 2, 25))


def _events():
    return {e["source_id"]: e for e in collect_sde.parse(FIX, now=NOW)}


def test_collector_dedups_and_survives_bad_records():
    ev = _events()
    assert set(ev) == {"a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8"}
    assert ev["a2"]["start_ts"].utcoffset().total_seconds() == 3600   # naive time -> Europe/Zurich


def test_verdicts_match_manual_review():
    v = {k: scoring.score(e)[1] for k, e in _events().items()}
    assert v["a1"] == "GO"       # free, core topic
    assert v["a2"] == "GO"
    assert v["a3"] == "GO"
    assert v["a4"] in ("GO", "MAYBE")
    assert v["a5"] == "SKIP"     # CHF 890
    assert v["a6"] == "SKIP"     # HR
    assert v["a7"] == "SKIP"     # far: needs an override to be shown
    assert v["a8"] == "SKIP"


def test_override_wins():
    ev = _events()["a5"]
    _, verdict, b = scoring.score(ev)
    verdict, b = scoring.apply_override(ev, verdict, b, {"imd ki-update": {"verdict": "GO", "note": "employer pays"}})
    assert verdict == "GO" and b["rule"] == "manual override"


def test_digest_renders_and_chunks():
    evs = []
    for e in _events().values():
        e["score"], e["verdict"], e["breakdown"] = scoring.score(e)
        e["opinion"] = expert.template_opinion(e["verdict"], e["breakdown"], e)
        evs.append(e)
    chunks = report.digest(sorted(evs, key=lambda e: e["start_ts"]) * 12, NOW)
    assert "personal digest" in chunks[0] and "\U0001F4C5" not in "".join(chunks)   # no emojis in private
    assert len(chunks) > 1 and all(len(c) <= 4096 for c in chunks)
    assert "<i>Note:</i>" in "".join(chunks) and "<script" not in "".join(chunks)


import pytest
LIVE = Path(__file__).parent / "live_sample.json"      # real feed sample, kept out of the public repo
needs_live = pytest.mark.skipif(not LIVE.exists(), reason="live feed sample not shipped")


@needs_live
def test_live_sample_regression():
    """46 events the first rubric rated GO/MAYBE on the live feed of 22 Dec 2026."""
    sample = json.loads((Path(__file__).parent / "live_sample.json").read_text(encoding="utf-8"))
    ov = scoring.load_overrides(str(Path(__file__).parent.parent / "deploy" / "overrides.example.json"))
    v = {}
    for e in collect_sde.parse(sample, now=NOW):
        _, verdict, b = scoring.score(e)
        v[e["title"]], _ = scoring.apply_override(e, verdict, b, ov)
    go = [t for t, x in v.items() if x == "GO"]
    assert 10 <= len(go) <= 18
    for must in ("Red Hat Summit", "Cloud Native Computing Meetup", "Applied AI Club", "DevOpsDays",
                 "Composable Kubernetes", "PRETRAIN", "GenAI Zürich 2027", "Voxxed Days Zürich"):
        assert any(must in t for t in go), must
    for never in ("Coffee Chats", "Voxxed Days Ticino", "Drupal", "Rust and Robotics"):
        assert all(v[t] == "SKIP" for t in v if never in t), never


def test_selector_retries_429_and_rejects_invented_phrase(monkeypatch):
    from kievents import config
    monkeypatch.setattr(config, "LLM_URL", "http://gw"); monkeypatch.setattr(config, "LLM_KEY", "k")
    monkeypatch.setattr(config, "LLM_RPM", 6000); monkeypatch.setattr(expert.time, "sleep", lambda s: None)
    replies = [
        (429, None),
        (200, '{"phrase": "quantisation and memory trade-offs on small GPUs"}'),            # invented
        (200, 'Sure: {"phrase": "runtime agent control with OpenTelemetry"}'),             # verbatim
    ]

    class Resp:
        def __init__(self, code, content): self.status_code, self._c, self.headers = code, content, {}
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": self._c}}]}
    calls = []
    monkeypatch.setattr(expert.requests, "post", lambda *a, **k: (calls.append(1), Resp(*replies[len(calls) - 1]))[1])
    ev = _events()["a2"]
    _, verdict, b = scoring.score(ev)
    desc, point, src, original = expert.write(ev, verdict, b)
    assert len(calls) == 3 and src == expert.source_tag() and original is None
    assert point == "Runtime agent control with OpenTelemetry." and desc == ev["description"]


def test_selector_falls_back_to_description_lead(monkeypatch):
    from kievents import config
    monkeypatch.setattr(config, "LLM_URL", "http://gw"); monkeypatch.setattr(config, "LLM_KEY", "k")
    monkeypatch.setattr(config, "LLM_RPM", 6000); monkeypatch.setattr(expert.time, "sleep", lambda s: None)

    class Resp:
        status_code, headers = 200, {}
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": '{"phrase": "GPU optimizations from scientific computing"}'}}]}
    monkeypatch.setattr(expert.requests, "post", lambda *a, **k: Resp())
    ev = _events()["a3"]
    desc, point, src, _orig = expert.write(ev, "GO", {})
    assert src == expert.lead_tag() and point == "Keynotes and tracks on AI, security and infrastructure."


def test_notes_come_from_the_record():
    from kievents import notes
    evs = list(_events().values())
    for e in evs:
        e["score"], e["verdict"], e["breakdown"] = scoring.score(e)
    n = {e["source_id"]: notes.build(e, e["breakdown"]) for e in evs}
    assert "vendor event, expect product focus" in n["a3"] and "price not published" in n["a3"]
    assert n["a1"] == []                                   # free, nothing to flag


def test_clash_between_two_go_events():
    from kievents import notes
    a, b = dict(_events()["a1"]), dict(_events()["a2"])
    b["start_ts"] = a["start_ts"]
    for e in (a, b):
        e["verdict"], e["breakdown"] = "GO", {}
    notes.mark_clashes([a, b])
    assert a["breakdown"]["clash"] == b["title"] and b["breakdown"]["clash"] == a["title"]


@needs_live
def test_clash_on_live_sample():
    from kievents import notes
    live = json.loads((Path(__file__).parent / "live_sample.json").read_text(encoding="utf-8"))
    le = collect_sde.parse(live, now=NOW)
    for e in le:
        e["score"], e["verdict"], e["breakdown"] = scoring.score(e)
    for e in le:
        if "GenAI Zürich 2027" in e["title"]:
            e["verdict"] = "GO"
    notes.mark_clashes(le)
    pre = next(e for e in le if e["title"].startswith("PRETRAIN"))
    assert pre["breakdown"]["clash"] == "GenAI Zürich 2027"


def test_language_detection():
    assert expert.is_english("Two evening sessions at Avanade on running AI agents responsibly")
    assert not expert.is_english("Filipe zeigt, wie agentische Setups in Schweizer Firmen bereits laufen und was das für die Organisation bedeutet")


def test_key_phrase_is_bolded_inside_description():
    ev = _events()["a2"]
    ev["score"], ev["verdict"], ev["breakdown"] = scoring.score(ev)
    ev["opinion"] = "Runtime agent control with OpenTelemetry."
    out = report.block(ev)
    assert "<b>Runtime agent control with OpenTelemetry</b>, then apéro" in out and "Key point" not in out
    assert "<i>Key point:</i> Runtime agent control with OpenTelemetry." in report.block(ev, compact=True)


def test_past_registration_deadline_is_flagged():
    from datetime import date
    from kievents import notes
    ev = {"cost_text": "CHF 50", "price_chf": 50, "description": "Conference; registration closes 21 December 2026."}
    assert notes.build(ev, {}, today=date(2026, 12, 22)) == ["registration closed on 21 December 2026"]
    assert notes.build(ev, {}, today=date(2026, 12, 20)) == ["register by 21 December 2026"]


def _public_rows(sample="live_sample.json"):
    if not (Path(__file__).parent / sample).exists():
        sample = "fixture_events.json"
    data = json.loads((Path(__file__).parent / sample).read_text(encoding="utf-8"))
    rows = []
    for e in collect_sde.parse(data, now=NOW):
        e["score"], e["verdict"], e["breakdown"] = scoring.score(e, "public")
        e["opinion"] = expert.template_opinion(e["verdict"], e["breakdown"], e)
        rows.append(e)
    return sorted(rows, key=lambda e: e["start_ts"])


def test_public_profile_ignores_price_and_distance():
    ev = _events()
    assert scoring.score(ev["a5"], "personal")[1] == "SKIP"          # IMD: CHF 890, management
    amld_personal, amld_public = scoring.score(ev["a7"], "personal"), scoring.score(ev["a7"], "public")
    assert amld_personal[1] == "SKIP" and amld_public[1] in ("GO", "MAYBE")   # Lausanne is fine for the channel
    pricey = dict(ev["a3"], cost_text="CHF 1,500", price_chf=1500.0, is_free=False, city="Geneva")
    assert scoring.score(pricey, "personal")[1] == "SKIP" and scoring.score(pricey, "public")[1] == "GO"
    assert scoring.score(ev["a6"], "public")[1] == "SKIP"            # HR event stays out everywhere


def test_public_digest_has_no_personal_or_admin_content():
    out = "".join(report.public_digest(_public_rows(), NOW, analysed=214))
    assert "Swiss AI Events | Weekly Digest" in out and "214 events analysed" in out
    for banned in ("SKIP", "[NEW]", "ceiling", "travel", "GO ", "MAYBE", "data cent", "simulat", "KI Events CH"):
        assert banned not in out, banned
    assert any(f"<b>{html_name}</b>" in out for html_name in
               ("Cloud Native &amp; Platform Engineering", "Observability &amp; Reliability"))


def test_public_card_fields_and_emoji_budget():
    ev = next(e for e in _public_rows("fixture_events.json") if e["source_id"] == "a8")
    ev["cost_text"] = "CHF 195 per session / CHF 365 full day (18 Jan); CHF 49 (22 Jan, CHF 10 students)"
    ev["organiser"], ev["language"] = "Example Org", "German"
    ev["registration_url"] = "https://example.org/reg-2027"
    card = report.public_card(ev)
    assert "CHF 195 per session / CHF 365 full day (18 Jan)" in card and "CHF 49 (22 Jan, CHF 10 students)" in card
    assert "Organiser: Example Org" in card and "Event language: German" in card
    assert "calendar.google.com" in card and "\U0001F550 15:00" in card
    emojis = [ch for ch in card if ord(ch) > 0x1F000]
    assert len(emojis) <= 5


def test_date_mismatch_and_language_detection():
    from kievents import notes
    from kievents.normalize import stated_language
    ev = dict(_events()["a1"], url="https://x.ch/events/ai-powered-sdlc-zurich-2026/")
    assert notes.date_mismatch(ev) and "verify the date" in " ".join(notes.build(ev, {}, personal=False))
    assert not notes.date_mismatch(dict(ev, url="https://x.ch/events/meetup-2027/"))
    assert not notes.date_mismatch(dict(ev, url="https://x.ch/events/12345/"))
    assert stated_language("Full-day German-language workshop for staff") == "German"
    assert stated_language("Free Teams webinar held in German and English") == "German and English"
    assert stated_language("Die agentische Organisation ist bereits Realität") is None     # never inferred


def test_polish_and_substantive_and_price_range():
    from kievents.normalize import polish, price_range
    assert polish("Plus hands-on labs, an exhibition floor and.") == "Hands-on labs, an exhibition floor."
    assert polish("runtime agent control using OpenTelemetry and OpenFeature") == "Runtime agent control using OpenTelemetry and OpenFeature."
    assert not expert.is_substantive("Keynotes, invited talks, break-outs and a poster fair")
    assert not expert.is_substantive("A podium discussion and a networking apéro")
    assert expert.is_substantive("four tracks on platform, AIOps and automation, security and virtualisation")
    assert expert.is_substantive("Fitting large models onto modest hardware")
    assert price_range("CHF 195 per session / CHF 365 full day (18 Jan), CHF 49 (22 Jan, CHF 10 students)") == (49.0, 365.0)
    assert price_range("CHF 301 early bird, CHF 360 standard, CHF 166 student") == (301.0, 360.0)
    assert price_range("Free (registration required)") is None


def test_dropped_comma_is_accepted_and_restored():
    src = "One question: what changes when AI agents, rather than people, become the most important users of an internal platform."
    said = "what changes when AI agents rather than people become the most important users"
    assert expert.is_verbatim(said, src)
    assert expert._as_written(said, src) == "what changes when AI agents, rather than people, become the most important users"
    assert not expert.is_verbatim("what changes when AI agents replace people", src)


def test_also_coming_up_heading_stays_with_its_list():
    chunks = report.public_digest(_public_rows(), NOW, analysed=214)
    for c in chunks:
        assert not c.rstrip().endswith("Also coming up</b>")


EPFL = {"languages": {1: "French", 2: "English"}, "events": [
    {"id": 1, "title": "GPU inference at scale: serving LLMs on HPC clusters", "start_date": "2027-02-10",
     "end_date": "2027-02-10", "start_time": "16:15:00", "end_time": "17:15:00",
     "description": "<p>Seminar on <strong>model serving</strong> with vLLM on Kubernetes.<br>Open to all.</p>",
     "place_and_room": "BC 420", "url_online_room": "", "canceled": "False", "is_internal": "False",
     "spoken_languages": ["https://memento.epfl.ch/api/v1/spoken_languages/2/?format=api"],
     "organizer": "<a href=\"x\">EPFL AI Center</a>", "registration": {"id": 3, "en_label": "Free"},
     "keywords": "AI, HPC", "category": {"code": "CONF", "en_label": "Conferences - Seminars"},
     "event_url": "https://memento.epfl.ch/event/gpu-inference", "link_url": ""},
    {"id": 2, "title": "Thesis defence on something", "start_date": "2027-02-11", "canceled": "False",
     "is_internal": "False", "category": {"code": "SOUTE"}},
    {"id": 3, "title": "Internal lab meeting", "start_date": "2027-02-12", "canceled": "False", "is_internal": "True"},
    {"id": 4, "title": "Cancelled talk", "start_date": "2027-02-12", "canceled": "True", "is_internal": "False"},
]}


def test_epfl_collector():
    from kievents import collect_epfl
    evs = collect_epfl.parse(EPFL)
    assert [e["title"] for e in evs] == ["GPU inference at scale: serving LLMs on HPC clusters"]
    e = evs[0]
    assert e["language"] == "English" and e["is_free"] and e["city"] == "Lausanne"
    assert e["venue"] == "EPFL, BC 420" and e["organiser"] == "EPFL AI Center"
    assert e["description"] == "Seminar on model serving with vLLM on Kubernetes. Open to all."
    assert e["start_ts"].hour == 16 and not e["all_day"]
    assert scoring.score(e, "public")[1] == "GO"
    assert scoring.score(e, "personal")[1] in ("MAYBE", "SKIP")      # travel
    card = report.public_card(dict(e, score=0, verdict="GO", breakdown=scoring.score(e, "public")[2]))
    assert "Event language: English" in card and "16:15 - 17:15" in card


def test_sources_merge_and_isolate_failures(monkeypatch):
    from kievents import collect_epfl, collect_manual, collect_sde, sources
    monkeypatch.setattr(collect_sde, "fetch", lambda: FIX)
    monkeypatch.setattr(collect_manual, "fetch", lambda: [dict(FIX["events"][0], id="dup")])   # same event again
    def boom():
        raise RuntimeError("EPFL API down")
    monkeypatch.setattr(collect_epfl, "fetch", boom)
    events, rep = sources.collect_all(now=NOW)
    assert len(events) == 8 and rep["manual"] == "0 kept of 1" and rep["epfl-memento"].startswith("FAILED")
    monkeypatch.setattr(collect_epfl, "fetch", lambda: EPFL)
    events, rep = sources.collect_all(now=NOW)
    assert len(events) == 9 and rep["epfl-memento"] == "1 kept of 1"


def test_university_seminar_without_core_topic_is_skipped():
    from kievents import collect_epfl
    rec = dict(EPFL["events"][0], id=9, title="BioEngineering Special Seminar",
               description="<p>Machine learning guided design of CAR-T cells for engineering immune responses.</p>",
               keywords="")
    ev = collect_epfl.parse({"languages": {}, "events": [rec]})[0]
    assert scoring.score(ev, "public")[1] == "SKIP" and scoring.score(ev, "personal")[1] == "SKIP"
    same_text_other_source = dict(ev, source="swissdataevents")
    assert scoring.score(same_text_other_source, "public")[1] == "MAYBE"


def test_non_english_phrase_is_verified_against_the_original(monkeypatch):
    from kievents import config
    monkeypatch.setattr(config, "LLM_URL", "http://gw"); monkeypatch.setattr(config, "LLM_KEY", "k")
    monkeypatch.setattr(config, "LLM_RPM", 6000); monkeypatch.setattr(expert.time, "sleep", lambda s: None)
    german = ("Der Kurs zeigt, wie produktive agentische LLM-Systeme mit Hybrid-Search RAG und einer "
              "Evaluationspipeline auf Kubernetes betrieben werden und was das für die Teams bedeutet.")
    replies = [
        '{"phrase": "production agentic LLM systems with hybrid-search RAG on Kubernetes"}',     # English: not in source
        '{"phrase": "produktive agentische LLM-Systeme mit Hybrid-Search RAG und einer Evaluationspipeline auf Kubernetes"}',
        '{"description_en": "The course shows how production agentic LLM systems are run.", "phrase_en": "production agentic LLM systems with hybrid-search RAG and an evaluation pipeline on Kubernetes"}',
    ]

    class Resp:
        status_code, headers = 200, {}
        def __init__(self, c): self._c = c
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": self._c}}]}
    calls = []
    monkeypatch.setattr(expert.requests, "post", lambda *a, **k: (calls.append(1), Resp(replies[len(calls) - 1]))[1])
    ev = dict(_events()["a1"], description=german)
    desc, point, src, original = expert.write(ev, "GO", {})
    assert len(calls) == 3 and src == expert.source_tag()
    assert original.startswith("Produktive agentische LLM-Systeme") and original.rstrip(".").lower() in german.lower()
    assert point.startswith("Production agentic LLM systems") and desc.startswith("The course shows")
    shown = dict(ev, opinion=point, opinion_original=original, description_en=desc,
                 verdict="GO", breakdown=scoring.score(ev, "public")[2])
    assert "(translated)" in report._public_line(shown)
    assert "(translated)" not in report._public_line(dict(shown, opinion_original=None))


def test_messages_are_split_between_entries_never_inside_one():
    rows = ["<b>Also coming up</b>", ""] + [
        f'{i:02d} Jan · Zurich · <a href="https://example.org/a/very/long/registration/url/{i}/{"x" * 90}">Event number {i} with a long title</a>'
        for i in range(1, 60)]
    chunks = report.chunk(["head", "\n".join(rows), "footer"])
    assert len(chunks) >= 2 and all(len(c) <= 4096 for c in chunks)
    for c in chunks:
        assert c.count("<a ") == c.count("</a>") and c.count("<b>") == c.count("</b>")
    assert sum(c.count("<a ") for c in chunks) == 59


def test_negative_keywords_apply_to_the_headline_only():
    ev = dict(_events()["a3"], description="Tracks on infrastructure and Kubernetes. Lunch included. "
              "One talk covers the scheduling policy of the GPU cluster and regulatory logging.")
    _, verdict, b = scoring.score(ev, "public")
    assert verdict == "GO" and b["against"] == []
    titled = dict(ev, title="Leadership lunch on AI policy")
    assert scoring.score(titled, "public")[2]["against"] != []


def test_empty_feed_is_an_outage_not_a_mass_cancellation(monkeypatch):
    from kievents import collect_epfl, collect_manual, collect_sde, sources
    monkeypatch.setattr(collect_sde, "fetch", lambda: {"events": []})
    monkeypatch.setattr(collect_manual, "fetch", lambda: [])
    monkeypatch.setattr(collect_epfl, "fetch", lambda: EPFL)
    events, rep = sources.collect_all(now=NOW)
    assert rep["swissdataevents"].startswith("FAILED") and not sources.is_ok(rep["swissdataevents"])
    assert sources.is_ok(rep["manual"]) and sources.is_ok(rep["epfl-memento"]) and len(events) == 1
