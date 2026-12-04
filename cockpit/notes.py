"""The pinned note: one standing fact per lead, in your own words.

There are now two kinds of note in this codebase and they are not the same
thing, so it is worth saying which is which before anything else.

**`calls.note` is history.** It is typed alongside a dial, it is stored on
that dial's row, and it never moves. "Rang 3x, shutter was down" is true of
that Tuesday and of no other day, and the call thread in the drawer reads
like a log because that is what it is.

**This is not history.** It is the one paragraph you want in front of you
*before* you dial: who the owner is, that the listed number reaches the
chemist next door and not the clinic, that they only pick up after four.
It survives every call, it is edited rather than appended, and it is the
first thing the drawer shows.

Rules, all of them consequences of that:

- **Edited in place, one row per lead.** An upsert, not an insert. A note
  with four revisions in it is a note nobody reads.
- **Clearing deletes the row.** An empty note is not a note - storing `''`
  would leave the Leads table showing a note marker against a business whose
  note you rubbed out last week.
- **It is cockpit state, not lead data.** Its own table, because `leads`
  belongs to the generator and this half of the app does not write there.
- **It changes nothing.** Writing a note does not touch outreach status, the
  send queue, the call ledger or any CSV. It is a note. That is the whole
  point of it being safe to type anything into.

This module is the only writer of `lead_notes`.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from .config import FIELDS, LEADS_TABLE

# Long enough for a paragraph about an owner and a wrong number; short enough
# that the column stays something you read at a glance in a drawer. The limit
# is here rather than in the router for the usual reason: the router is not
# allowed a second opinion about what a note is.
MAX_LEN = 2000


class NotAllowed(Exception):
    """A note that would be wrong to write. The message is for a person."""


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# The join, so every lead the browser sees carries its note
#
# Same shape as `calls.LATEST_JOIN`: SQL text expecting the leads table
# aliased `l`, used by `db.py` on every browsing query. One copy, so a note
# shown in the table cannot disagree with the one in the drawer.
# --------------------------------------------------------------------------

JOIN = f"""
    LEFT JOIN lead_notes ln ON ln.place_id = l.{FIELDS['place_id']}
"""

COLS = """
    ln.body       AS note_body,
    ln.updated_at AS note_at
"""


def to_note(row: sqlite3.Row) -> dict | None:
    """The note half of a joined row, or None when there isn't one.

    Null rather than an empty shape, unlike `calls.to_calls` - a lead nobody
    has rung still has a call state (zero dials), but a lead with no note has
    no note, and the UI's question is "is there something to read".
    """
    keys = row.keys()
    if "note_body" not in keys or not row["note_body"]:
        return None
    return {"body": row["note_body"], "updated_at": row["note_at"]}


# --------------------------------------------------------------------------
# Reading and writing one
# --------------------------------------------------------------------------

def _lead_exists(db: sqlite3.Connection, place_id: str) -> None:
    row = db.execute(
        f"SELECT 1 FROM {LEADS_TABLE} WHERE {FIELDS['place_id']} = ?",
        (place_id,)).fetchone()
    if not row:
        raise NotAllowed(f"No lead with place_id {place_id}")


def get(db: sqlite3.Connection, place_id: str) -> dict | None:
    row = db.execute(
        "SELECT body, updated_at FROM lead_notes WHERE place_id = ?",
        (place_id,)).fetchone()
    return {"body": row["body"], "updated_at": row["updated_at"]} if row else None


def save(db: sqlite3.Connection, place_id: str, body: str) -> dict | None:
    """Write this lead's note, or clear it.

    Whitespace-only is a clear, not a note made of spaces: the box is emptied
    by selecting everything and pressing delete, and that has to mean what it
    looks like it means.
    """
    _lead_exists(db, place_id)
    text = (body or "").strip()

    if not text:
        return clear(db, place_id)

    if len(text) > MAX_LEN:
        raise NotAllowed(
            f"That note is {len(text)} characters; the limit is {MAX_LEN}. "
            "A note is what you need in front of you while the phone rings - "
            "anything longer belongs in the call log below it.")

    with db:
        db.execute(
            """INSERT INTO lead_notes (place_id, body, updated_at)
                    VALUES (?, ?, ?)
               ON CONFLICT(place_id) DO UPDATE SET body       = excluded.body,
                                                   updated_at = excluded.updated_at""",
            (place_id, text, _now()))
    return get(db, place_id)


def clear(db: sqlite3.Connection, place_id: str) -> None:
    """Rub it out. Deletes the row rather than storing an empty string, so
    the note marker in the Leads table goes with it."""
    with db:
        db.execute("DELETE FROM lead_notes WHERE place_id = ?", (place_id,))
    return None


def count(db: sqlite3.Connection) -> int:
    """How many leads carry a note. One statement, for the dashboard."""
    return db.execute("SELECT COUNT(*) FROM lead_notes").fetchone()[0]
