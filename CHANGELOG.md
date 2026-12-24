# Changelog

## 1.0.0 (24 Dec 2026)

First public release. The pipeline has been running unattended since this date.

### Pipeline
- Three sources behind a registry with per-source fault isolation: swissdataevents.ch JSON
  feed, EPFL Memento REST API, hand-maintained JSON file.
- Cross-source deduplication on date plus normalised title.
- Two scoring profiles (public, personal) stored per event with a JSON breakdown.
- Topic categories derived from matched rubric keywords.

### LLM
- Free-text opinions removed after a live test showed invented facts.
- Extractive key-phrase selection with a deterministic verbatim check.
- Format-only phrases rejected; dangling connectors trimmed; dropped commas tolerated and the
  source punctuation restored.
- Translation of German and French descriptions.
- Pacing under the gateway rate limit, retry with backoff on 429 and 5xx.
- Results cached by content hash, model and prompt version; failed selections remembered.

### Output
- Public channel: weekly digest by topic, card per new top pick, hashtags, calendar link.
- Private chat: GO / MAYBE / SKIP digest with notes on budget, travel, deadlines and clashes.
- Prices in source wording, ranges for multi-tier events.
- Event language only from a source field or an explicit statement.
- Note when an event link carries a different year than the event date.

### Operations
- systemd timers (daily, weekly) with an install script.
- `check`, `chatid`, `takes`, `show` and `dry-run` commands.
- Idempotent schema that doubles as the migration.
