"""The pinned note on a lead. Read it, write it, rub it out.

Thin, like the rest: every call here is one call into `cockpit/notes.py`,
which is the only module that writes `lead_notes`. Nothing in this file knows
how long a note may be or what an empty one means - both are decisions, and
decisions live next door.

Its own router rather than three more endpoints on `leads.py`, because the
leads router's write paths all go through `outreach.py` and a note goes
through nothing of the sort: it touches no status, no queue, no ledger and no
CSV. Keeping it separate is how that stays true.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import notes
from ..config import DB_PATH
from ..db import connect

router = APIRouter(prefix="/api/notes", tags=["notes"])


def _db():
    return connect(DB_PATH)


class NoteIn(BaseModel):
    # Whatever you need in front of you while the phone rings. Whitespace-only
    # is a clear, not a note made of spaces - `notes.save` decides that.
    body: str = ""


@router.get("/{place_id}")
def read(place_id: str) -> dict:
    """This lead's note, or `null`. Not an empty string: a lead with no note
    has no note, and the browser's question is whether there is anything to
    read."""
    db = _db()
    try:
        return {"note": notes.get(db, place_id)}
    finally:
        db.close()


@router.put("/{place_id}")
def write(place_id: str, body: NoteIn) -> dict:
    """Save it. An upsert - one note per lead, edited in place, because a note
    with four revisions stacked up in it is a note nobody reads."""
    db = _db()
    try:
        return {"note": notes.save(db, place_id, body.body)}
    except notes.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()


@router.delete("/{place_id}")
def erase(place_id: str) -> dict:
    """Rub it out. Deletes the row rather than storing an empty string, so the
    marker in the Leads table goes with it."""
    db = _db()
    try:
        notes.clear(db, place_id)
        return {"note": None}
    finally:
        db.close()
