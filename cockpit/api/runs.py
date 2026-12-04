"""Starting scrapes, watching them, and reading the history back.

Thin, like every router here: the supervision lives in cockpit/runner.py. The
one thing this file really decides is how the log gets to the browser, and the
answer is server-sent events - a scrape is a one-way stream of lines from
server to page, which is exactly the shape SSE has and exactly the shape a
WebSocket would be overkill for.
"""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import places, runner

router = APIRouter(prefix="/api/runs", tags=["runs"])

# How often the stream looks for new output. A scrape prints a line every few
# seconds at best, so a quarter second is already imperceptible and costs a
# list slice.
POLL_SECONDS = 0.25

# Proxies and browsers drop a connection that says nothing. A comment frame is
# ignored by EventSource but keeps the socket alive through a long website
# check that prints nothing for a minute.
HEARTBEAT_SECONDS = 15.0


class RunIn(BaseModel):
    city: str = Field(min_length=1)
    categories: list[str] = []
    all_categories: bool = False
    refresh: bool = False
    limit: int | None = None
    no_website_check: bool = False


@router.post("", status_code=201)
def start(body: RunIn) -> dict:
    """Preflight and spawn. 409 means it was refused before anything ran, and
    the message says why in words rather than a code."""
    try:
        return runner.start(
            city=body.city.strip(),
            cats=[c.strip() for c in body.categories if c.strip()],
            all_categories=body.all_categories,
            refresh=body.refresh,
            limit=body.limit,
            no_website_check=body.no_website_check,
        )
    except runner.RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("")
def history(limit: int = 25) -> dict:
    """Recent runs, newest first. `active` is what the Generate page reattaches
    to after a refresh, so a reload mid-scrape shows the scrape instead of an
    empty form."""
    live = runner.busy()
    return {"active": live.id if live else None,
            "runs": runner.recent(min(max(limit, 1), 100))}


# --------------------------------------------------------------------------
# The run queue
#
# Declared above /{run_id} on purpose: that path converts to an int, so a
# request for /api/runs/queue would 422 rather than fall through to here.
# --------------------------------------------------------------------------

class QueueIn(RunIn):
    """A sweep of several cities, worked one at a time.

    `city` is inherited and stays optional-in-practice: pass `cities`, or
    pass `state` and let the server expand it to every city configured under
    it. One of the three has to name at least one city.
    """
    city: str = ""
    cities: list[str] = []
    state: str = ""


@router.post("/queue", status_code=201)
def queue(body: QueueIn) -> dict:
    """Accept a list of cities and start the first one.

    Still one scrape at a time - this changes who does the waiting, not how
    many browsers Google sees.
    """
    wanted = [c.strip() for c in body.cities if c.strip()]
    if body.city.strip():
        wanted.insert(0, body.city.strip())

    if body.state.strip():
        try:
            state = places.clean_state(body.state)
        except places.PlacesError as exc:
            raise HTTPException(400, str(exc)) from exc
        in_state = [p["city"] for p in places.places()
                    if (p.get("state") or "") == state]
        if not in_state:
            raise HTTPException(
                404, f"No cities are tagged {state}. Tag them on the Generate "
                     f"page first - the state map is what this expands.")
        wanted += [c for c in in_state if c not in wanted]

    try:
        return runner.enqueue(
            cities=wanted,
            cats=[c.strip() for c in body.categories if c.strip()],
            all_categories=body.all_categories,
            refresh=body.refresh,
            limit=body.limit,
            no_website_check=body.no_website_check,
        )
    except runner.RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/queue")
def queued() -> dict:
    """What is waiting, and what is going right now."""
    live = runner.busy()
    return {"active": live.id if live else None, "pending": runner.pending()}


@router.delete("/queue")
def drop_queue() -> dict:
    """Drop everything still waiting. The running scrape is left alone."""
    return {"cancelled": runner.cancel_pending()}


@router.post("/queue/resume")
def resume() -> dict:
    """Start the queue moving after a server restart.

    Nothing auto-starts on boot: `uvicorn --reload` restarts on every file
    save, and a scrape launching itself a dozen times an afternoon is worse
    than pressing a button once.
    """
    try:
        started = runner.resume()
    except runner.RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"started": started, "pending": runner.pending()}


@router.get("/{run_id}")
def one(run_id: int) -> dict:
    run = runner.get(run_id)
    if not run:
        raise HTTPException(404, f"No run #{run_id}")
    return run


@router.post("/{run_id}/cancel")
def cancel(run_id: int) -> dict:
    try:
        return runner.cancel(run_id)
    except runner.RunRefused as exc:
        raise HTTPException(409, str(exc)) from exc


def _frame(event: str, data: dict) -> str:
    # JSON in the data field, always: a business name with a newline in it
    # would otherwise split into two events and corrupt the stream.
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.get("/{run_id}/stream")
async def stream(run_id: int, request: Request, since: int = 0) -> StreamingResponse:
    """The run's output, replayed from the top and then followed live.

    `since` exists for a reconnect that already has the first N lines; the
    default of 0 is the useful case, because replaying the whole log is what
    makes a browser refresh cost nothing.
    """
    run = runner.get(run_id)
    if not run:
        raise HTTPException(404, f"No run #{run_id}")

    async def events() -> AsyncIterator[str]:
        yield _frame("run", run)
        index = max(since, 0)
        quiet = 0.0
        step = run.get("step")
        while True:
            # A closed tab leaves this generator running until something tells
            # it not to; the scrape itself is unaffected either way.
            if await request.is_disconnected():
                return

            lines, finished = runner.log_lines(run_id, index)
            for text in lines:
                yield _frame("line", {"i": index, "text": text})
                index += 1

            # Cheap enough to check every pass, and it only says anything on
            # the four or five occasions a run changes phase.
            current = runner.step_of(run_id)
            if current and current != step:
                step = current
                yield _frame("step", {"step": step})

            if lines:
                quiet = 0.0
            elif finished:
                # Re-read the row: status, exit code and the parsed counts are
                # only true once the process has actually exited.
                ended = dict(runner.get(run_id) or run)
                # By now the next queued city has already been started by the
                # finishing run's own thread. Naming it here is what lets the
                # page follow a state sweep from one city to the next instead
                # of going quiet until someone reloads.
                live = runner.busy()
                ended["next"] = live.id if live and live.id != run_id else None
                ended["pending"] = len(runner.pending())
                yield _frame("end", ended)
                return
            else:
                quiet += POLL_SECONDS
                if quiet >= HEARTBEAT_SECONDS:
                    quiet = 0.0
                    yield ": ping\n\n"

            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Nginx buffers proxied responses by default, which turns a live
            # log into one lump at the end. Harmless when nothing is in front.
            "X-Accel-Buffering": "no",
        },
    )
