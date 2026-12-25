-- ki-events schema. Apply once on shared-postgres, database ki_events.
CREATE TABLE IF NOT EXISTS events (
    id               bigserial PRIMARY KEY,
    dedup_key        text NOT NULL UNIQUE,
    source           text NOT NULL,
    source_id        text,
    title            text NOT NULL,
    start_ts         timestamptz NOT NULL,
    end_ts           timestamptz,
    city             text,
    region           text,
    venue            text,
    online           boolean NOT NULL DEFAULT false,
    format           text,
    topics           text[] NOT NULL DEFAULT '{}',
    organiser        text,
    description      text,
    description_en   text,
    cost_text        text,
    is_free          boolean NOT NULL DEFAULT false,
    price_chf        numeric(10,2),
    url              text,
    registration_url text,
    content_hash     text NOT NULL,
    score            integer,
    verdict          text CHECK (verdict IN ('GO','MAYBE','SKIP')),
    breakdown        jsonb,
    opinion          text,
    opinion_source   text,              -- 'llm:<model>' or 'template'
    opinion_hash     text,              -- content_hash the opinion was written for
    first_seen       timestamptz NOT NULL DEFAULT now(),
    last_seen        timestamptz NOT NULL DEFAULT now(),
    alerted_at       timestamptz,
    digested_at      timestamptz
);
CREATE INDEX IF NOT EXISTS events_start_idx   ON events (start_ts);
CREATE INDEX IF NOT EXISTS events_verdict_idx ON events (verdict, start_ts);

CREATE TABLE IF NOT EXISTS runs (
    id          bigserial PRIMARY KEY,
    started_at  timestamptz NOT NULL DEFAULT now(),
    mode        text NOT NULL,
    fetched     integer,
    new_events  integer,
    changed     integer,
    llm_calls   integer,
    sent        integer,
    error       text
);

-- r7: two scoring profiles (personal, public) and extra event fields.
-- This file is idempotent: re-run it on an existing database to migrate.
ALTER TABLE events ADD COLUMN IF NOT EXISTS all_day   boolean NOT NULL DEFAULT false;
ALTER TABLE events ADD COLUMN IF NOT EXISTS time_text text;
ALTER TABLE events ADD COLUMN IF NOT EXISTS language  text;      -- only when the source states it

CREATE TABLE IF NOT EXISTS event_profile (
    dedup_key   text NOT NULL REFERENCES events (dedup_key) ON DELETE CASCADE,
    profile     text NOT NULL CHECK (profile IN ('personal','public')),
    score       integer,
    verdict     text CHECK (verdict IN ('GO','MAYBE','SKIP')),
    breakdown   jsonb,
    alerted_at  timestamptz,
    digested_at timestamptz,
    PRIMARY KEY (dedup_key, profile)
);
CREATE INDEX IF NOT EXISTS event_profile_verdict_idx ON event_profile (profile, verdict);

-- carry over the pre-r7 personal verdicts and their sent markers
INSERT INTO event_profile (dedup_key, profile, score, verdict, breakdown, alerted_at, digested_at)
SELECT dedup_key, 'personal', score, verdict, breakdown, alerted_at, digested_at
FROM events WHERE verdict IS NOT NULL
ON CONFLICT DO NOTHING;

-- r12: source health, original-language key phrase, notice for events a source stopped listing
ALTER TABLE events ADD COLUMN IF NOT EXISTS opinion_original text;      -- verified phrase in the source language
ALTER TABLE events ADD COLUMN IF NOT EXISTS gone_notified_at timestamptz;

CREATE TABLE IF NOT EXISTS source_health (
    source     text PRIMARY KEY,
    last_ok    timestamptz,
    last_run   timestamptz NOT NULL DEFAULT now(),
    last_count integer,
    last_error text
);
