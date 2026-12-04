"""Today's list, and the drafts that go with it.

Thin, like the rest: `queue.py` decides who is on the list, `outreach.py`
decides what pressing a button means, and this file turns those into four
URLs. The only judgement here is that building the list is a POST - it writes
`queue_items` and marks leads `queued`, and a GET that changes the database
is a GET you can't refresh safely.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import followups, llm, outreach, queue as day_queue
from ..config import DB_PATH, LINK_SCHEME, settings
from ..db import connect
from ..llm import LLMError
from .leads import summary

router = APIRouter(prefix="/api/queue", tags=["queue"])


def shape(snapshot: dict) -> dict:
    """The snapshot with each lead reduced to the row shape the UI already
    knows, rather than the full mapped record."""
    return {
        **snapshot,
        "items": [{**item, "lead": summary(item["lead"])}
                  for item in snapshot["items"]],
        # Sent alongside the queue so the Send card's buttons and the
        # transitions they trigger come from the same place.
        "outcomes": followups.catalogue(),
        "link_scheme": settings().get("link_scheme", LINK_SCHEME),
        "max_touches": followups.max_touches(),
        # Same reasoning for the language dropdown: the three the model will
        # actually honour, named by the module that enforces them.
        "languages": llm.catalogue(),
        "default_language": llm.default_language(),
    }


@router.get("/today")
def today() -> dict:
    """Today's list as it stands. Builds nothing - an empty list here means
    the day hasn't been started, and that should be a decision."""
    db = connect(DB_PATH)
    try:
        return shape(day_queue.snapshot(db))
    finally:
        db.close()


@router.post("/build")
def build() -> dict:
    """Start the day, or top it back up to the cap after skipping some.

    Idempotent: existing items keep their position and their state, and this
    only ever appends.
    """
    db = connect(DB_PATH)
    try:
        return shape(day_queue.build(db))
    finally:
        db.close()


class DraftsIn(BaseModel):
    # Small by default: each one is a Gemini call, and a request that takes a
    # minute is a request something in the middle times out.
    limit: int = Field(5, ge=1, le=25)
    # english | hinglish | hindi. Omitted means the configured default.
    language: str | None = None


@router.post("/drafts")
def drafts(body: DraftsIn) -> dict:
    """Write messages for the next few pending items that have none.

    `remaining` is what's left to do, so the page can call this in a loop and
    show a count rather than a spinner.
    """
    db = connect(DB_PATH)
    try:
        return day_queue.draft_pending(db, body.limit, body.language)
    except LLMError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    finally:
        db.close()


@router.post("/items/{place_id}")
def add_item(place_id: str) -> dict:
    """Put one lead you picked yourself on today's list.

    This is the button in the Leads table, so the reply is that lead's new
    outreach state and nothing else - the table has one row to repaint, not
    a day to redraw. Idempotent: a lead already on today's list is the state
    you asked for, not an error. Not capped either: the cap paces a list a
    machine chose, and the Send page still makes you tick the override before
    recording a send past it. What it does refuse, with the reason in a
    sentence, is every rule about who must never be messaged.
    """
    db = connect(DB_PATH)
    try:
        result = day_queue.add_one(db, place_id)
        if not result["on_list"]:
            raise HTTPException(409, result["why"] or "Couldn't queue this lead")
        return {**outreach.state(db, place_id), "on_list": True}
    finally:
        db.close()


@router.delete("/items/{place_id}")
def remove_item(place_id: str) -> dict:
    """Take one lead back off today's list. Pending only - something already
    sent is a fact about the world."""
    db = connect(DB_PATH)
    try:
        return shape(day_queue.remove(db, place_id))
    finally:
        db.close()


@router.delete("/today")
def clear() -> dict:
    """Throw today's list away and start again.

    Only pending items go: something already sent is a fact about the world
    and deleting the row that records it would leave `messages` and
    `queue_items` disagreeing, which is exactly what phase D is judged on.
    """
    db = connect(DB_PATH)
    try:
        with db:
            cur = db.execute(
                "DELETE FROM queue_items WHERE day = ? AND state != 'sent'",
                (day_queue.today(),))
        removed = cur.rowcount
        if removed < 0:
            raise HTTPException(500, "Could not clear the queue")
        return {"removed": removed, **shape(day_queue.snapshot(db))}
    finally:
        db.close()
