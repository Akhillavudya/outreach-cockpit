"""Cold calls: logging one, undoing one, and the two lists built from them.

Thin, like the rest. Every write is one call into `cockpit/calls.py`, which
is the only module that writes the `calls` table, and every read is one call
into the same place. Nothing here decides anything - not what a disposition
means, not what counts as a dial, not when a callback is due.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import calls
from ..config import DB_PATH
from ..db import connect
from .leads import summary

router = APIRouter(prefix="/api/calls", tags=["calls"])


def _db():
    return connect(DB_PATH)


# --- the fixed lists -----------------------------------------------------
# Registered before /{place_id}: FastAPI matches in declaration order, and
# "catalogue" is a perfectly good place_id as far as a path parameter knows.

@router.get("/catalogue")
def catalogue() -> dict:
    """The four buttons, and what each one does. One source, so a label in
    the browser cannot drift from the row it writes."""
    return {"dispositions": calls.catalogue()}


@router.get("/today")
def today(day: str | None = Query(None, description="An outreach day; "
                                                    "defaults to today")) -> dict:
    """The day's tally: dials, and how they broke down.

    The outreach day, not the calendar one - a session that runs past
    midnight is one afternoon's work and is counted as one.
    """
    db = _db()
    try:
        return {**calls.day_tally(db, day),
                "callbacks": calls.scheduled(db, day),
                "target": calls.target_for(db, day)}
    finally:
        db.close()


class TargetIn(BaseModel):
    # Dials, not messages. Validated in cockpit/calls.py, which owns the
    # bounds - a router that knew what a sane target was would be a second
    # opinion about it.
    target: int
    day: str | None = None


@router.get("/target")
def target(day: str | None = Query(None, description="An outreach day; "
                                                     "defaults to today")) -> dict:
    """What the day is aiming at, and how far through it you are.

    A target, not a cap. Nothing enforces it; the header counts towards it.
    """
    db = _db()
    try:
        return calls.target_for(db, day)
    except calls.NotAllowed as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        db.close()


@router.put("/target")
def choose_target(body: TargetIn) -> dict:
    """Set this day's target. One row per day, overwritten in place - a
    target is a decision, not a history."""
    db = _db()
    try:
        return calls.set_target(db, body.target, body.day)
    except calls.NotAllowed as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        db.close()


@router.delete("/target")
def drop_target(day: str | None = Query(None)) -> dict:
    """Back to the `dial_target` knob for this day."""
    db = _db()
    try:
        return calls.clear_target(db, day)
    except calls.NotAllowed as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        db.close()


@router.get("/due")
def due(limit: int = Query(50, ge=1, le=200)) -> dict:
    """Callbacks that have come due, soonest first, with the lead attached.

    Shaped through `leads.summary` like every other lead the API hands over.
    `calls.due` returns the cockpit's own mapping - `business_name`,
    `phone_display` - and a browser that is typed against the row shape reads
    those as undefined and renders a card with no name on it.
    """
    db = _db()
    try:
        return {"day": calls.work_day(),
                "leads": [summary(lead) for lead in calls.due(db, limit=limit)],
                "callbacks": calls.scheduled(db)}
    finally:
        db.close()


# --- one lead ------------------------------------------------------------

@router.get("/{place_id}")
def one(place_id: str) -> dict:
    """This lead's call state and every dial against it, newest first."""
    db = _db()
    try:
        return {"state": calls.state(db, place_id),
                "history": calls.history(db, place_id)}
    finally:
        db.close()


class CallIn(BaseModel):
    # callback | permission | not_picked | not_interested
    outcome: str = Field(min_length=1)
    # Required for `callback` and ignored for the rest. What an
    # <input type="datetime-local"> sends is accepted as-is.
    callback_at: str | None = None
    note: str = ""


@router.post("/{place_id}", status_code=201)
def log(place_id: str, body: CallIn) -> dict:
    """Record one dial. Always an insert - two calls to the same business are
    two dials, which is what the tally is counting."""
    db = _db()
    try:
        return calls.log(db, place_id, body.outcome,
                         callback_at=body.callback_at, note=body.note)
    except calls.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()


@router.post("/{place_id}/undo")
def undo(place_id: str) -> dict:
    """Take back the last call logged against this lead.

    One row, so pressing it twice walks two calls back rather than clearing
    the history. It exists because the alternative to a one-press undo is a
    lead permanently struck through by a fat finger.
    """
    db = _db()
    try:
        return calls.undo(db, place_id)
    except calls.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()
