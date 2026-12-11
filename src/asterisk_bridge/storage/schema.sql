-- Схема хранилища asterisk-bridge, версия 1.
-- Источник истины — docs/Development_Plan.md, §5.2.

CREATE TABLE IF NOT EXISTS calls (
  call_id         TEXT PRIMARY KEY,
  tenant          TEXT NOT NULL,
  call_direction  TEXT NOT NULL,      -- inbound|outbound|internal
  call_cid_num    TEXT,
  call_callee_num TEXT,
  did             TEXT,
  started_at      REAL NOT NULL,      -- epoch
  ended_at        REAL,
  noanswer        INTEGER,
  has_record      INTEGER DEFAULT 0,
  state           TEXT NOT NULL,      -- active|ended|stale
  stale_reason    TEXT,
  recording_url   TEXT                -- ссылка на запись (record_ready)
);
CREATE INDEX IF NOT EXISTS idx_calls_started ON calls(started_at);
CREATE INDEX IF NOT EXISTS idx_calls_tenant ON calls(tenant, started_at);

CREATE TABLE IF NOT EXISTS legs (
  dial_id       TEXT PRIMARY KEY,
  call_id       TEXT NOT NULL REFERENCES calls(call_id),
  seq           INTEGER NOT NULL,
  cid_num       TEXT,
  callee_num    TEXT,
  direction     TEXT,
  from_queue    TEXT,
  started_at    REAL,
  answered_at   REAL,
  ended_at      REAL,
  dial_status   TEXT,                 -- ANSWER|BUSY|CANCEL|CONGESTION|NOANSWER
  wait_duration REAL DEFAULT 0,
  talk_duration REAL DEFAULT 0,
  UNIQUE(call_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_legs_call ON legs(call_id);

CREATE TABLE IF NOT EXISTS recordings (
  id         INTEGER PRIMARY KEY,
  call_id    TEXT NOT NULL,
  dial_id    TEXT,
  path       TEXT NOT NULL,           -- абсолютный путь
  url        TEXT NOT NULL,           -- https://<host>/record?file=...
  started_at REAL,
  ended_at   REAL,
  size       INTEGER,
  sent       INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_recordings_call ON recordings(call_id);

CREATE TABLE IF NOT EXISTS outbox (
  id              INTEGER PRIMARY KEY,
  call_id         TEXT NOT NULL,
  event           TEXT NOT NULL,
  dial_id         TEXT,
  dedupe_key      TEXT NOT NULL UNIQUE,
  payload         TEXT NOT NULL,
  created_at      REAL NOT NULL,
  next_attempt_at REAL NOT NULL,
  attempts        INTEGER DEFAULT 0,
  status          TEXT NOT NULL,        -- pending|sent|dead
  last_error      TEXT
);
CREATE INDEX IF NOT EXISTS idx_outbox_ready ON outbox(status, next_attempt_at);

CREATE TABLE IF NOT EXISTS delivery_attempts (
  id          INTEGER PRIMARY KEY,
  outbox_id   INTEGER NOT NULL,
  at          REAL NOT NULL,
  http_status INTEGER,
  error       TEXT
);

CREATE TABLE IF NOT EXISTS schema_version (
  id    INTEGER PRIMARY KEY CHECK (id = 1),
  value TEXT NOT NULL
);
