# Swiss AI Events

**A niche digest of AI infrastructure, MLOps and platform engineering events in Switzerland: collected, filtered and ranked automatically, published to a Telegram channel, with an LLM that is only allowed to quote.**

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Tests](https://img.shields.io/badge/tests-27%20passing-brightgreen)
![LLM](https://img.shields.io/badge/LLM-on--prem%20qwen2.5--7b-informational)
![Database](https://img.shields.io/badge/database-PostgreSQL-336791)
![License](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/status-running%20in%20production-success)

![Architecture](docs/img/architecture.png)

Public channel: [t.me/SwissAIEvents](https://t.me/SwissAIEvents)

## Highlights

| | |
|---|---|
| **Sources** | 3: swissdataevents.ch (JSON feed), EPFL Memento (REST API), a hand-maintained file for organisers without a feed |
| **Volume** | about 300 upcoming events per run, 13 top picks and 15 further events in the public digest |
| **Two audiences** | public channel (technical relevance only) and a personal digest (budget, travel, overrides) from one pipeline |
| **Verdicts** | computed in code from a transparent rubric; every filtered event keeps a stated reason |
| **LLM role** | extractive only: translation, plus selection of one key phrase that must be a verbatim substring of the source |
| **Hallucination control** | deterministic check in code; a phrase that is not word-for-word in the source is rejected |
| **Inference** | on-prem, qwen2.5-7b on a Tesla P100 behind a LiteLLM gateway with per-consumer quotas |
| **Operations** | systemd timers, per-source fault isolation, rate-limit pacing with backoff, preflight `check` command |
| **Tests** | 27 unit tests, no network needed |

## Table of contents

- [What it does](#what-it-does)
- [The result](#the-result)
- [Why the LLM is only allowed to quote](#why-the-llm-is-only-allowed-to-quote)
- [Two scoring profiles](#two-scoring-profiles)
- [Sources](#sources)
- [Design rules](#design-rules)
- [Install](#install)
- [Commands](#commands)
- [Operations](#operations)
- [Project log](#project-log)
- [Roadmap](#roadmap)
- [Data and attribution](#data-and-attribution)

## What it does

Every morning the pipeline collects AI-related events from its sources, removes duplicates,
scores each event against two profiles, lets a local LLM pick the most informative phrase from
each description, and publishes:

- to a **public Telegram channel**: a weekly digest grouped by technical topic, and a full
  card for each newly listed top pick;
- to a **private chat**: the same events judged for one reader as GO / MAYBE / SKIP, with
  practical notes (price not published, registration deadline, vendor event, date clash).

## The result

The public weekly digest, grouped by topic. The line under each title is a quote from the event
listing, selected by the model and verified by code.

![Public digest in the channel](docs/img/channel-digest.png)

*Figure 1. Weekly digest in the public channel: date, city and price range, linked title, verbatim key phrase.*

![Public digest, second part](docs/img/channel-digest-2.png)

*Figure 2. Further sections of the same digest. Multi-tier prices are shown as a range (CHF 49-365).*

The personal profile is strict. On the first full run it kept 31 of 214 events and recorded
why each of the other 183 was dropped.

![What happened to 214 events](docs/img/filter-outcome.png)

*Figure 3. Outcome of one run for the personal profile. Nothing is dropped silently.*

## Why the LLM is only allowed to quote

The first version asked the model for a two-sentence expert opinion per event. With a 7B model
and a strict "never invent" prompt, the output looked plausible and was wrong:

| Event | What the model wrote | In the source? |
|---|---|---|
| Applied AI meetup | "quantisation and memory trade-offs" | No. Copied from the example in the prompt. |
| Inaugural lecture on AI and scientific computing | "GPU optimizations" | No. |
| DevOps conference | "talks like those on Kubernetes or GitOps" | No talks were announced. |
| Multi-day programme | "costs CHF 49 per session" | Wrong tier, wrong unit. |
| Vendor summit with an AIOps track | "lacks detailed operations content" | Contradicts the record. |

Fabrication is an architecture problem, not a prompt problem. The fix was to change the role
of the model:

1. The model **selects**. It copies one phrase of 6 to 24 consecutive words out of the
   description.
2. The code **verifies**. The phrase must be a substring of the description (case, quotes and
   commas normalised). Otherwise it is rejected and the model gets one more attempt.
3. A phrase that only describes logistics (keynotes, apéro, poster fair) is rejected as well.
4. If both attempts fail, the opening clause of the description is used. That outcome is
   stored, so the event is not retried until its text, the model or the prompt changes.
5. For German and French listings the phrase is selected and verified **in the original
   language**. Only then is it translated, and the English line is published with the mark
   "(translated)". A translation is never presented as a verified quote.

In short: **LLM-assisted translation and extractive key-phrase selection with deterministic
verbatim validation to reduce hallucination risks.** Verdicts, prices, dates and notes never
pass through the model.

## Two scoring profiles

One event, two questions. The channel asks "is this technically relevant for AI and
infrastructure engineers in Switzerland?" The personal digest asks "should this one reader go?"

| Criterion | Public channel | Personal digest |
|---|---|---|
| Technical relevance (keyword rubric) | yes | yes |
| Event format | yes | yes |
| Price ceiling | no | yes |
| Travel distance | no | yes |
| Manual overrides | separate file | separate file |
| Output | top picks by topic, "also coming up" | GO / MAYBE / SKIP with reasons |

The rubric lives in `kievents/rubric.py` as plain data: core keywords (GPU, HPC, Kubernetes,
inference, MLOps, observability ...) at 18 points, general ones at 10, negatives at -15
(management, HR, policy ...). A top pick needs at least one core keyword. Events from university
calendars need a core keyword to be listed at all, because seminars from every discipline
mention machine learning in passing.

## Sources

| Source | Access | Notes |
|---|---|---|
| swissdataevents.ch | JSON feed | backbone, about 220 events, rebuilt daily |
| memento.epfl.ch | documented REST API | EPFL public calendar; the only source with a confirmed event-language field |
| manual | JSON file | organisers with no feed (CSCS, PASC); each entry cites the organiser page |

Checked and not added: CSCS (no feed, mostly public visits), ETH AI Center (no feed; its public
events run through Luma, which the backbone already lists), hpc-ch.org (events category not
maintained).

When two sources list the same event (same date, same normalised title) the first source in
`kievents/sources.py` wins. A failing source is logged and skipped; the run continues.

## Design rules

- **Facts come from the source record.** Title, date, time, place, price and links are never
  generated. Prices are shown in the source wording, in full.
- **No estimates.** A missing price stays "price not listed".
- **Event language only when stated.** It is taken from a source field or an explicit phrase
  ("held in German"). It is never inferred from the language of the description.
- **Scope is deliberate.** This is a niche digest for AI infrastructure and MLOps, not a
  catalogue of every AI event. A top pick needs a core infrastructure keyword.
- **Negative keywords are judged on the headline only** (title, topics, organiser). In a full
  description "policy" may be a reinforcement-learning policy and "lunch" an agenda item.
- **A vanished event is not republished.** Events a healthy source stops listing drop out of
  the digests, and the operator is told. A source outage or an empty feed hides nothing.
- **Every verdict is explainable.** The score breakdown is stored as JSON next to the verdict.
- **Operator decisions win.** An overrides file pins a verdict by title, per profile.
- **Emojis only as field markers** in public event cards (date, time, place, cost, links),
  five at most. None in code, logs, documentation or the personal digest.

## Install

Requirements: Python 3.11+, PostgreSQL, an OpenAI-compatible LLM endpoint (LiteLLM, vLLM,
Ollama), a Telegram bot.

```bash
git clone https://github.com/maltsev-andrey/swiss-ai-events.git
cd swiss-ai-events
python3.11 -m venv venv
venv/bin/python -m pip install -r requirements.txt pytest
venv/bin/python -m pytest -q tests

# smoke test: live feeds, no database, no LLM, no Telegram
venv/bin/python -m kievents.run dry-run --profile public
```

Configuration is environment-only. Copy `deploy/env.example` to `/etc/ki-events/env`
(mode 600), fill in the DSN, the gateway URL and key, the bot token and the two chat ids, then:

```bash
set -a; . /etc/ki-events/env; set +a
venv/bin/python -c "import psycopg,os;c=psycopg.connect(os.environ['KIEV_DB_DSN']);c.execute(open('db/schema.sql').read());c.commit()"
venv/bin/python -m kievents.run check          # preflight: env, DB, gateway, both chats
bash deploy/install-timers.sh                  # daily and weekly systemd timers
```

`db/schema.sql` is idempotent and doubles as the migration script.

## Commands

```
python -m kievents.run check [--send]                      preflight, prints no secrets
python -m kievents.run chatid                              find the private chat id
python -m kievents.run dry-run --profile public            no DB, no Telegram
python -m kievents.run takes                               collect, score, select key phrases, send nothing
python -m kievents.run show --profile public --cards 3     preview what the channel would get
python -m kievents.run show --profile personal             preview the personal digest
python -m kievents.run weekly [--only public|personal]     send the weekly digests
python -m kievents.run daily  [--only public|personal]     send alerts for new events
```

## Operations

- **Schedule:** Monday 07:40 weekly digest; Tuesday to Sunday 07:40 collect, score, announce
  new top picks (at most five cards per run).
- **Rate limits:** LLM calls are paced under the gateway quota and retried on 429 with backoff.
- **Idempotence:** key phrases are cached by content hash, model and prompt version; an
  unchanged event costs no model call.
- **Audit:** table `runs` records every run with counts and errors; `event_profile.breakdown`
  explains every verdict.

```bash
journalctl -u ki-events-weekly.service -n 20 --no-pager
psql "$KIEV_DB_DSN" -c "SELECT started_at, mode, fetched, new_events, llm_calls, sent, error FROM runs ORDER BY id DESC LIMIT 10;"
```

## Project log

| Date | Milestone |
|---|---|
| 22 Dec 2026 | Phase 1: collector, rubric scoring, Telegram digest. First live run: 214 events. |
| 22 Dec 2026 | Rubric tightened after the live run (28 GO was not a shortlist; 14 is). |
| 22 Dec 2026 | Free-text LLM opinions tested on real data and rejected: invented topics and prices. |
| 22 Dec 2026 | LLM redesigned as a verbatim selector with a substring check; notes moved to code. |
| 23 Dec 2026 | Two scoring profiles, public channel format, full prices, calendar links, date check. |
| 24 Dec 2026 | Format-only phrases rejected, price ranges, comma-tolerant matching. |
| 24 Dec 2026 | Second source (EPFL Memento), manual source, source registry with fault isolation. |
| 24 Dec 2026 | Strict rule for university calendars. Unattended operation started. |
| 24 Dec 2026 | 1.0.1 after an external code review: phrases verified in the original language, stale events hidden, safe message splitting. |

See [CHANGELOG.md](CHANGELOG.md) for details.

## Roadmap

- Early-bird deadline alerts; detection of changed dates, prices and venues
- A hand-labelled test set to measure precision and recall of the rubric
- More sources where a feed or API exists
- Web calendar view and ICS export of top picks
- Larger local model for phrase selection, keeping the verbatim check

## Data and attribution

Event data comes from [swissdataevents.ch](https://swissdataevents.ch), which permits reuse
with a link back to the event page, from the public [EPFL Memento](https://memento.epfl.ch)
API, and from organisers' own pages. Every published entry links to its source. Details change:
check the organiser page before registering.

This repository contains the pipeline code only. It ships no event data apart from a small
hand-written test fixture.

## License

MIT, see [LICENSE](LICENSE).
