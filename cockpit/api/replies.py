"""Reading replies.

The classifier reads a pasted reply and proposes one of four labels. It never
applies one - that happens on `POST /api/leads/{place_id}/reply`, with a label
you confirmed, because three of them append `donotcall.csv` and a CSV that
outlives this database should not be written on a model's guess.

The other three endpoints here are lists: who you are waiting on, who is owed
a follow-up today, and what has already been pasted in. All reads, all through
`db.py`.
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import followups
from ..config import DB_PATH, work_day
from ..db import awaiting_reply, connect, followups_due, recent_replies
from ..llm import REPLY_LABELS, LLMError, classify_reply
from ..queue import overdue_days
from .leads import summary

router = APIRouter(prefix="/api/replies", tags=["replies"])


class ClassifyIn(BaseModel):
    text: str = Field(min_length=1)


@router.post("/classify")
def classify(body: ClassifyIn) -> dict:
    """`label` is null when the model won't commit - that's a real answer, and
    the UI shows it as 'you decide' rather than guessing on your behalf."""
    try:
        label, reason = classify_reply(body.text)
    except LLMError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    return {"label": label, "reason": reason}


def _row(lead: dict) -> dict:
    """A lead as the inbox lists it: the table row shape, plus the last thing
    you said to it where that was read."""
    shaped = summary(lead)
    if "last_out" in lead:
        shaped["last_out"] = lead["last_out"]
        shaped["replies"] = lead.get("replies", 0)
    return shaped


@router.get("/inbox")
def inbox(limit: int = Query(100, ge=1, le=500)) -> dict:
    """Everything the Replies page opens with, in one request.

    `labels` is the outcome catalogue with the four the classifier can pick
    marked, so the buttons and the transitions they trigger come from the same
    place as the Send card's - one table, no drift.
    """
    day = work_day()
    db = connect(DB_PATH)
    try:
        # Which of the due follow-ups are already on today's Send list.
        #
        # `db.followups_due` and `queue._candidates("followup")` are two
        # separately written queries over the same rows, kept independent so
        # this module stays write-free. Independent is fine; silent was not -
        # the same lead appeared here as "due" and there as a queue item with
        # neither one admitting the other existed, which is what made one
        # queue feel like two. Marking it here is what turns them back into
        # one list with two doors.
        on_list = {r[0] for r in db.execute(
            "SELECT place_id FROM queue_items WHERE day = ? "
            " AND state IN ('pending', 'sent')", (day,))}
        worked = {r[0] for r in db.execute(
            "SELECT place_id FROM queue_items WHERE day = ? AND state = 'sent'",
            (day,))}

        due = []
        for lead in followups_due(db, day, limit):
            row = _row(lead)
            row["on_queue"] = lead["place_id"] in on_list
            row["sent_today"] = lead["place_id"] in worked
            row["overdue_days"] = overdue_days(
                lead["outreach"].get("next_followup_at"), day)
            due.append(row)

        return {
            "day": day,
            "awaiting": [_row(l) for l in awaiting_reply(db, limit)],
            "due": due,
            "recent": recent_replies(db, 30),
            "labels": [{**o, "classifier": o["key"] in REPLY_LABELS}
                       for o in followups.catalogue()],
        }
    finally:
        db.close()
