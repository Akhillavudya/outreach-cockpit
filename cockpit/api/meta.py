"""What the UI needs before it can render anything.

The city and category lists come from config.yaml rather than from the
database on purpose: the dropdowns have to offer what `run.py` will accept,
which includes cities you have not scraped yet. The database only says where
you have already been.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from fastapi import APIRouter

from .. import calls as call_log, llm, queue as day_queue
from ..config import (DB_PATH, GEMINI_MODEL, LINK_SCHEME, categories, cities,
                      gemini_api_key, is_sandbox, sender, settings)
from ..db import connect, messageable

router = APIRouter(prefix="/api", tags=["meta"])

REQUIRED_TABLES = {"outreach", "messages", "runs", "drafts", "queue_items",
                   "calls", "call_targets"}


def _tables(db: sqlite3.Connection) -> set[str]:
    return {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def _today() -> str:
    return dt.date.today().isoformat()


def _progress(db: sqlite3.Connection, tables: set[str]) -> dict:
    """How much of today's queue is done. Zeroes until phase D fills it."""
    if "queue_items" not in tables:
        return {"sent": 0, "skipped": 0, "planned": 0}
    row = db.execute(
        """SELECT COUNT(*)                                        AS planned,
                  SUM(state = 'sent')                             AS sent,
                  SUM(state = 'skipped')                          AS skipped
             FROM queue_items WHERE day = ?""", (_today(),)).fetchone()
    return {"planned": row["planned"] or 0,
            "sent": row["sent"] or 0,
            "skipped": row["skipped"] or 0}


@router.get("/meta")
def meta() -> dict:
    """Everything the shell needs on boot, in one request."""
    db = connect(DB_PATH)
    try:
        tables = _tables(db)
        pool = len(messageable(db))
        total = db.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        scraped = [dict(r) for r in db.execute(
            """SELECT city, COUNT(*) AS n FROM leads
                GROUP BY city ORDER BY n DESC""")]
        progress = _progress(db, tables)
        # The cap the header strip draws has to be the cap the Send page
        # enforces, ramp and health hold included - not the raw config number.
        cap = (day_queue.cap_for(db) if "messages" in tables
               else {"cap": settings()["daily_cap"]})
        # The phone's headline, for the header strip: dials today against
        # what you said you were aiming at. Keyed on work_day() inside
        # calls.py, not on _today() below - the header has to roll over at
        # 5am with the ledger it is counting, or an 01:00 dial lands in
        # yesterday's tally and today's strip reads zero.
        dials = (call_log.target_for(db)
                 if {"calls", "call_targets"} <= tables else None)
    finally:
        db.close()

    knobs = settings()
    return {
        "cities": cities(),
        "categories": categories(),
        "messageable": pool,
        "leads_total": total,
        # Cities that actually have rows, newest scrape first. The dropdown
        # offers all eight; this says where you have already been.
        "scraped": scraped,
        "migrated": REQUIRED_TABLES <= tables,
        "gemini_key": bool(gemini_api_key()),
        "model": GEMINI_MODEL,
        # A cockpit pointed at a copy looks exactly like one pointed at your
        # real history. The UI says so in a banner rather than letting you
        # find out from a workbook a week later.
        "db": DB_PATH,
        "sandbox": is_sandbox(),
        "link_scheme": knobs.get("link_scheme", LINK_SCHEME),
        # The three languages a draft can be written in, and which one is
        # picked when nobody says. Both come from llm.py, so the dropdown
        # cannot offer something the prompt doesn't enforce.
        "languages": llm.catalogue(),
        "default_language": llm.default_language(),
        # Who the messages introduce themselves as, and what they sign off
        # with - shown on the Send page so a wrong name is caught before it
        # goes out rather than after.
        "sender": sender(),
        "daily_cap": cap["cap"],
        "cap_detail": cap,
        "today": {"date": _today(), **progress},
        # None until the migration has run; the header falls back to
        # showing nothing rather than to a target of zero.
        "dials_today": dials,
    }
