"""The dashboard, and the one button that regenerates a workbook.

Thin, like the rest. `stats.py` does the counting and `runner.py` supervises
run.py; this file turns them into two URLs. The only decision it makes is that
the whole dashboard is one request - every tile is a fact about the same
moment, and four requests would let them disagree by a send.

The rebuild lives here rather than under /api/runs because it is a dashboard
action: the city cards are where you notice a workbook is stale. It still goes
through the same registry, so it shows up in the run history and the SSE log
like any other run.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import runner, stats
from ..config import DB_PATH
from ..db import connect

router = APIRouter(prefix="/api", tags=["stats"])

# How many recent runs the dashboard lists. Five: enough to see whether last
# night worked, few enough that it isn't the run history over again.
RECENT_RUNS = 5


@router.get("/stats")
def overview(weeks: int = Query(stats.WEEKS, ge=1, le=52)) -> dict:
    """Every number on the dashboard, in one read."""
    db = connect(DB_PATH)
    try:
        return {**stats.overview(db, weeks), "runs": runner.recent(RECENT_RUNS)}
    finally:
        db.close()


class RebuildIn(BaseModel):
    city: str = Field(min_length=1)


@router.post("/excel/rebuild", status_code=201)
def rebuild(body: RebuildIn) -> dict:
    """`python run.py --city X --rebuild-only`, started and supervised.

    Scrapes nothing. It reads the database, applies do-not-call and clients,
    and writes the call sheet again - merging back the columns you own in the
    workbook. 409 means the preflight refused it, in a sentence: another run
    is going, the city isn't in config.yaml, or the file is open in Excel.
    """
    try:
        return runner.rebuild(body.city)
    except runner.RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc
