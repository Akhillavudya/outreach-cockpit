"""Create the cockpit's tables inside leads.db. Idempotent.

    python -m cockpit.migrate

Additive only. The lead generator's `leads` table is the product of every
scrape you've run and the cockpit has no business touching it, so this
snapshots its schema before and after and refuses to report success if a
single column moved.
"""

from __future__ import annotations

import os
import sys

from .config import DB_PATH, RUNS_DIR
from .db import connect, leads_columns

SCHEMA = """
CREATE TABLE IF NOT EXISTS outreach (
    place_id         TEXT PRIMARY KEY,   -- FK -> leads.place_id
    status           TEXT DEFAULT 'new', -- new | queued | sent | replied | cold | won | dnc
    outcome          TEXT,               -- positive | not_now | negative | wrong_number |
                                          -- removed, plus the two the sweep writes itself:
                                          -- no_reply (ignored all three touches) and
                                          -- lapsed (a follow-up came due and never went out)
    attempt_count    INTEGER DEFAULT 0,
    last_touch_at    TEXT,               -- ISO8601
    next_followup_at TEXT,               -- ISO8601 date; NULL = nothing scheduled
    block_flag       INTEGER DEFAULT 0,  -- 1 = I reported this number blocked me
    archived_at      TEXT,               -- ISO8601; set = hidden from the Leads table.
                                          -- Cockpit-only visibility, not an outreach state.
    updated_at       TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id    TEXT NOT NULL,
    direction   TEXT NOT NULL,           -- 'out' (I sent) | 'in' (their reply)
    body        TEXT NOT NULL,
    classified  TEXT,                    -- for 'in' rows: the AI label, if any
    created_at  TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_place    ON messages(place_id);
CREATE INDEX IF NOT EXISTS idx_outreach_followup ON outreach(next_followup_at);

-- One row per `python run.py ...` started from the UI. `argv` is stored
-- verbatim so a run that produced surprising leads can be explained a month
-- later without guessing which flags were ticked.
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    city          TEXT NOT NULL,
    categories    TEXT NOT NULL,       -- JSON array; ["*"] = --all-categories
    argv          TEXT NOT NULL,       -- JSON array, the exact command
    status        TEXT NOT NULL,       -- queued | running | done | failed | cancelled
                                       -- queued = accepted, waiting its turn.
                                       -- One scrape at a time is a hard rule;
                                       -- being the scheduler for it was not.
    pid           INTEGER,
    started_at    TEXT NOT NULL,       -- ISO8601
    finished_at   TEXT,
    exit_code     INTEGER,
    leads_new     INTEGER,             -- parsed out of "41 new, 6 refreshed"
    leads_updated INTEGER,
    on_list       INTEGER,             -- parsed out of "118 on the call list"
    log_path      TEXT,                -- data/runs/<id>.log
    localities_done TEXT               -- JSON array of the localities this run
                                       -- actually searched, read off the same
                                       -- stdout the totals come from. A city
                                       -- sweep that dies at 14 of 24 says which
                                       -- 14; without it the log is the only
                                       -- record and you read it by eye.
);

-- AI drafts live here, not in `messages`, because `messages` is the record of
-- what was actually sent. A draft you regenerated four times and never sent
-- must not show up in history as four messages to that business.
CREATE TABLE IF NOT EXISTS drafts (
    place_id   TEXT PRIMARY KEY,       -- FK -> leads.place_id
    body       TEXT NOT NULL,
    touch      INTEGER NOT NULL DEFAULT 1,  -- 1 opener | 2 issue angle | 3 last
    model      TEXT,
    lang       TEXT,                   -- english | hinglish | hindi
    created_at TEXT DEFAULT (datetime('now'))
);

-- The day's queue, persisted. Built once per day so that refreshing the page,
-- skipping a lead, or coming back after lunch shows the same list in the same
-- order rather than reshuffling the work underneath you.
CREATE TABLE IF NOT EXISTS queue_items (
    day      TEXT NOT NULL,            -- YYYY-MM-DD, the *outreach* day: it
                                        -- rolls over at cockpit.day_start_hour,
                                        -- not at midnight, so an evening that
                                        -- runs past 00:00 stays one day
    place_id TEXT NOT NULL,            -- FK -> leads.place_id
    position INTEGER NOT NULL,
    reason   TEXT NOT NULL,            -- new | followup | manual
    state    TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | skipped | expired
                                        -- expired = a day you planned and never
                                        -- worked, closed out by the next build
    PRIMARY KEY (day, place_id)
);

CREATE INDEX IF NOT EXISTS idx_queue_day ON queue_items(day, position);
-- Four write paths look this table up by lead across every day it might be
-- on (a send, a reply, an outcome, an archive). Without this they are full
-- scans of a table that grows by a queue a day, forever.
CREATE INDEX IF NOT EXISTS idx_queue_place ON queue_items(place_id, state);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);
-- The cap and the ramp both count outbound messages by date; the health rate
-- reads inbound ones by label.
CREATE INDEX IF NOT EXISTS idx_messages_sent ON messages(direction, created_at);

-- One row per dial. The cold-calling ledger: the phone is worked before
-- WhatsApp is, and until this table existed the only thing the database
-- could count was messages - so a day spent on the phone reading forty
-- numbers out loud left no trace at all.
--
-- A row is written for every call you log, including the ones nobody
-- answered, because "how many did I dial" is the number that says whether
-- the afternoon happened. The lead's CURRENT call state is the newest row,
-- which is why nothing here is ever updated in place: you fix a mis-click by
-- logging what actually happened, or by deleting the last row.
CREATE TABLE IF NOT EXISTS calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id    TEXT NOT NULL,          -- FK -> leads.place_id
    day         TEXT NOT NULL,          -- YYYY-MM-DD, the *outreach* day, so
                                        -- an evening past midnight is one day
    outcome     TEXT NOT NULL,          -- callback | permission | not_picked |
                                        -- not_interested. cockpit/calls.py owns
                                        -- the list.
    callback_at TEXT,                   -- ISO8601; set only on `callback`
    note        TEXT,
    created_at  TEXT NOT NULL
);

-- The Leads table joins the newest call per lead on every row, and the
-- dashboard counts a day's dials; those are the two shapes.
CREATE INDEX IF NOT EXISTS idx_calls_place ON calls(place_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_calls_day   ON calls(day, outcome);
-- The callbacks-due list reads this and nothing else.
CREATE INDEX IF NOT EXISTS idx_calls_back  ON calls(callback_at)
    WHERE callback_at IS NOT NULL;


-- One free-text note per lead: the thing you want in front of you BEFORE
-- you dial, not a record of a dial that already happened.
--
-- Deliberately separate from `calls.note`. That one is stuck to the row it
-- was typed on and is history - "rang 3x, shutter down" is true of that
-- Tuesday and of nothing else. This one is the standing fact about the
-- business: who the owner is, which number actually reaches them, that the
-- listed number belongs to the chemist next door. It survives every dial,
-- it is edited rather than appended, and clearing it deletes the row rather
-- than storing an empty string - a note you rubbed out is not a blank note.
--
-- Its own table rather than a column on `leads`, because `leads` belongs to
-- the generator and the cockpit does not write to it. Ever.
CREATE TABLE IF NOT EXISTS lead_notes (
    place_id   TEXT PRIMARY KEY,       -- FK -> leads.place_id
    body       TEXT NOT NULL,          -- never empty; see notes.py
    updated_at TEXT NOT NULL
);


-- How many dials you said you were going to do on a given day.
--
-- A row per day, not one number in config.yaml, because a target is a
-- decision you make on the day: Saturday afternoon and a Tuesday evening
-- after work are not the same afternoon, and a target you cannot move is one
-- you start ignoring. A day with no row here uses the `dial_target` knob as
-- its default, so the common case writes nothing at all.
--
-- Note what this is NOT. `daily_cap` is a ceiling the send loop enforces and
-- refuses to go past. This is a target: nothing checks it, nothing stops at
-- it, and going over is a good day rather than an error.
CREATE TABLE IF NOT EXISTS call_targets (
    day        TEXT PRIMARY KEY,        -- YYYY-MM-DD, the *outreach* day
    target     INTEGER NOT NULL,        -- dials aimed at
    updated_at TEXT NOT NULL
);
"""

EXPECTED_TABLES = ("outreach", "messages", "runs", "drafts", "queue_items",
                   "calls", "call_targets", "lead_notes")
EXPECTED_INDEXES = ("idx_messages_place", "idx_outreach_followup",
                    "idx_queue_day", "idx_queue_place",
                    "idx_runs_started", "idx_messages_sent",
                    "idx_calls_place", "idx_calls_day", "idx_calls_back")

# Columns added after a table's first CREATE TABLE IF NOT EXISTS, which is a
# no-op against a database that already has the table. Each one needs an
# explicit ALTER on an existing `outreach` row set - this is that list.
_ADDED_COLUMNS = (
    ("outreach", "archived_at", "TEXT"),
    ("drafts", "lang", "TEXT"),
    ("runs", "localities_done", "TEXT"),
)


def _add_missing_columns(db) -> None:
    for table, column, decl in _ADDED_COLUMNS:
        cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def migrate(db_path: str = DB_PATH) -> int:
    db = connect(db_path)
    try:
        before = leads_columns(db)
        if not before:
            raise SystemExit(
                f"No `leads` table in {db_path}. Run the lead generator first:\n"
                '    python run.py --city Shillong --category "Dental Clinics"'
            )

        db.executescript(SCHEMA)
        _add_missing_columns(db)
        db.commit()

        after = leads_columns(db)
        if before != after:
            raise SystemExit(
                "ABORT: the `leads` schema changed during migration. "
                "Nothing in the cockpit is allowed to do that."
            )

        names = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','index')")}
        missing = [n for n in EXPECTED_TABLES + EXPECTED_INDEXES if n not in names]
        if missing:
            raise SystemExit(f"ABORT: not created: {', '.join(missing)}")

        counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in EXPECTED_TABLES}

        # Where the runner will write raw stdout, one file per run.
        os.makedirs(RUNS_DIR, exist_ok=True)

        print(f"\n  {db_path}")
        print(f"  leads untouched: {len(before)} columns, "
              f"{db.execute('SELECT COUNT(*) FROM leads').fetchone()[0]} rows")
        for table in EXPECTED_TABLES:
            print(f"  {table}: ready ({counts[table]} rows)")
        print(f"  indexes: {', '.join(EXPECTED_INDEXES)}")
        print(f"  run logs: {RUNS_DIR}")
        print()
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(migrate())
