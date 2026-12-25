# Changelog

## 1.0.1 (24 Dec 2026)

Fixes from an external review of 1.0.0.

- **Verification of translated phrases.** The key phrase of a German or French listing was
  checked against the model's own translation. It is now selected and verified in the original
  language, translated afterwards, and published with the mark "(translated)".
- **Stale events.** Events that a healthy source no longer lists are left out of digests and
  alerts, and the operator gets a private notice for recommended ones. Source health is
  recorded per run; an outage or an empty feed is treated as a failure, not as cancellations.
- **Message splitting.** A long block is split at line ends, never inside an entry, so a
  message can no longer end inside an HTML tag.
- **Announced markers.** Only events actually published in a digest are marked as announced.
  Events are announced once, when they enter the digest window.
- **Counts.** The "more" figure in the digest header equals the number of listed events.
- **Negative keywords** are applied to title, topics and organiser, not to the full description.
- Channel scope stated: AI infrastructure, MLOps and platform engineering.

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
