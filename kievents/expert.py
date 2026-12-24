"""Key point of an event, chosen by the local LLM acting as a selector.

The model does not write an opinion. It copies the single most valuable phrase for an
infrastructure engineer out of the event description, word for word, and the code checks that
the phrase really is in the description. A phrase that is not verbatim is rejected, so the model
cannot add facts. German/French descriptions are translated first and the phrase is taken from
the translation. Verdict and practical notes come from code (scoring.py, notes.py).

Calls are paced under the gateway rpm limit and retried on 429. On any failure the lead of the
description is used instead, so a report always goes out."""
import json
import logging
import re
import time

import requests

from . import config
from . import rubric as R
from .normalize import polish

log = logging.getLogger("kievents.expert")
PROMPT_VERSION = "p4"

SYSTEM = (
    "You are a senior AI engineer with long hands-on experience in LLM infrastructure, GPU "
    "computing and MLOps. You select, you do not write. Reply with one JSON object and nothing else."
)

USER = """Reader: {profile}

Event title: {title}
Event description:
\"\"\"{description}\"\"\"

Task: from the description, copy the ONE phrase that matters most to this reader: the concrete
technical subject: a named talk, technology, method or track. Prefer the words that say WHAT is
covered over words about the format of the day (keynotes, networking, apéro, poster fair, demos).
Copy it word for word, 6 to 24 consecutive words, exactly as written. Do not rephrase, shorten,
merge or add words. Do not start or end in the middle of a list.
{translate}
Return JSON: {keys}"""

_NON_ENGLISH = re.compile(
    r"\b(der|die|das|und|mit|für|von|eine[rnms]?|nicht|wird|sich|über|les|des|une|pour|avec|dans|"
    r"sur|est|qui|comment)\b", re.I)

_last_call = 0.0


def source_tag():
    return f"llm:{config.LLM_MODEL}:{PROMPT_VERSION}"


def lead_tag():
    """Marks an event the model answered for but could not give a valid phrase. Not retried
    until the event text, the model or the prompt version changes."""
    return f"lead:{config.LLM_MODEL}:{PROMPT_VERSION}"


def is_english(text):
    words = len((text or "").split())
    return words == 0 or len(_NON_ENGLISH.findall(text)) / words < 0.08


def _norm(s):
    s = (s or "").lower().replace("\u2019", "'").replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", re.sub(r"[\"\u201c\u201d,]", "", s)).strip(" .;:-")   # commas ignored


def is_verbatim(phrase, source):
    p = _norm(phrase)
    return 4 <= len(p.split()) <= 30 and p in _norm(source)


def _as_written(phrase, source):
    """Return the phrase with the source's own punctuation (the model may drop commas)."""
    words = [re.escape(w) for w in re.sub(r"[,\"\u201c\u201d]", "", phrase).split()]
    m = re.search(r"[,\"\u201c\u201d]*\s+".join(words), source, re.I) if words else None
    return m.group(0) if m else phrase


def _tidy(phrase):
    return polish(phrase)


_LOGISTICS = re.compile(r"keynotes?|ap[ée]ro|networking|poster|reception|drinks|food|break[- ]?outs?|"
                        r"exhibition|q&a|pizza|registration|showing what they built", re.I)


def is_substantive(phrase):
    """False for phrases that only describe the format of the day (keynotes, apéro, poster fair)
    and name no technical subject from the rubric."""
    text = phrase.lower().replace("-", " ")
    has_topic = any(re.search(r"(?<![a-zäöü])" + re.escape(k), text) for k in R.CORE + R.GOOD)
    return has_topic or not _LOGISTICS.search(phrase)


def lead(text, max_words=22):
    """Code-only fallback: the opening clause of the description."""
    first = re.split(r"(?<=[.;:])\s|\s[\u2014\u2013]\s", (text or "").strip())[0]
    words = first.split()
    cut = " ".join(words[:max_words])
    return _tidy(cut) if len(words) <= max_words else _tidy(cut)[:-1] + "..."


def template_opinion(verdict, b, ev=None):
    if ev is not None and ev.get("description"):
        return lead(ev["description"])
    matched = ", ".join((b.get("matched") or [])[:3]) or "partial topic match"
    return f"Topics: {matched}."


def _extract_json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(m.group(0)) if m else None


def _post(body):
    """One gateway call: paced under the rpm limit, retried on 429/5xx with backoff."""
    global _last_call
    gap = 60.0 / max(1, config.LLM_RPM)
    for attempt in range(4):
        wait = _last_call + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        r = requests.post(config.LLM_URL.rstrip("/") + "/v1/chat/completions", json=body,
                          headers={"Authorization": f"Bearer {config.LLM_KEY}"},
                          timeout=config.LLM_TIMEOUT)
        if r.status_code == 429 or r.status_code >= 500:
            try:
                pause = float(r.headers.get("Retry-After", ""))
            except ValueError:
                pause = 15.0 * (attempt + 1)
            log.info("gateway %s, retry in %.0fs", r.status_code, pause)
            time.sleep(min(pause, 90))
            continue
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    raise RuntimeError("gateway still rate-limited after 4 attempts")


def write(ev, verdict, breakdown):
    """Return (description_en, key_point, source)."""
    source_desc = ev.get("description") or ""
    fallback = (source_desc or None, template_opinion(verdict, breakdown, ev), "template")
    if not (config.LLM_URL and config.LLM_KEY) or not source_desc:
        return fallback
    english = is_english(source_desc)
    translate = "" if english else (
        "The description is not in English. First translate it faithfully into English as "
        "\"description_en\" (max 45 words, no added facts). Then copy the phrase from your translation.\n")
    keys = '{"phrase": "..."}' if english else '{"description_en": "...", "phrase": "..."}'
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": USER.format(profile=R.PROFILE, title=ev.get("title"),
                                                description=source_desc[:1500], translate=translate, keys=keys)},
    ]
    try:
        for _attempt in (1, 2):
            raw = _post({"model": config.LLM_MODEL, "temperature": 0.0, "max_tokens": 260,
                         "messages": messages})
            data = _extract_json(raw) or {}
            desc = source_desc if english else re.sub(r"\s+", " ", str(data.get("description_en") or "")).strip()
            phrase = str(data.get("phrase") or "")
            if desc and is_verbatim(phrase, desc) and is_substantive(phrase):
                return desc, _tidy(_as_written(phrase, desc)), source_tag()
            if desc and is_verbatim(phrase, desc):
                why = ("that phrase only describes the format of the event. Copy the phrase that names "
                       "the technical subject instead, word for word.")
            else:
                why = ("the phrase is not a word-for-word copy of consecutive words from the description. "
                       "Copy 6 to 24 consecutive words exactly.")
            log.info("phrase rejected for %r: %s (%r)", ev.get("title"), why.split(".")[0], phrase[:80])
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "Rejected: " + why}]
        log.warning("no usable phrase for %r after two attempts, using the description lead", ev.get("title"))
        return fallback[0], fallback[1], lead_tag()
    except Exception as exc:
        log.warning("key point failed for %r (%s), using the description lead", ev.get("title"), exc)
        return fallback
