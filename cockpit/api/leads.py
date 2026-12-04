"""Leads: browsing them, and the four buttons that change one.

The reads are the top half and they are all SELECTs. The bottom half - draft,
sent, skip, outcome - changes state, and not one line of that change is
written here: every one calls a function in `outreach.py`, which is the only
module allowed to move a lead's status. A router that writes its own UPDATE is
how four endpoints end up disagreeing about what `sent` means.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import links as deep_links
from .. import outreach
from ..config import DB_PATH
from ..db import SORTS, WEAK_WEB, by_place_id, connect, detail, search, tree
from ..llm import LLMError

router = APIRouter(prefix="/api/leads", tags=["leads"])


def summary(lead: dict) -> dict:
    """The lead as a table row talks about it - and the facts that make a
    message personal. Deliberately not `dict(lead)`: the API shape should
    change when someone decides it should, not because a column was added to
    a scrape."""
    return {
        "place_id": lead["place_id"],
        "name": lead["business_name"],
        "phone": lead["phone_display"],
        "phone_digits": lead["phone_digits"],
        "area": lead["area"],
        "city": lead["city"],
        "category": lead["category"],
        "web_status": lead["web_status"],
        "issues": lead["issues"],
        "rating": lead["rating"],
        "reviews": lead["review_count"],
        "website": lead["website"],
        "chain": lead["chain"],
        "closed": bool(lead.get("closed")),
        "maps_link": lead["maps_link"],
        "is_prospect": lead["is_prospect"],
        "last_updated": lead.get("last_updated"),
        # Present on anything that came through the joined queries; the two
        # phase-1 endpoints below hand back a lead without it.
        "outreach": lead.get("outreach"),
        # What the phone last said. Always the same shape - a lead nobody has
        # rung reads as zero dials, not as null.
        "calls": lead.get("calls"),
        # The pinned note, or null. Null rather than "" on purpose: a lead
        # with no note has no note, and the table's question is whether
        # there is anything to read before you dial.
        "note": lead.get("note"),
    }


def full(lead: dict) -> dict:
    """Everything the drawer shows. The row, plus the fields that are only
    worth reading when you have decided to look at one business."""
    return {
        **summary(lead),
        "lead_id": lead["lead_id"],
        "address": lead.get("address"),
        "hours": lead.get("hours"),
        "call_window": lead.get("call_window"),
        "first_seen": lead.get("first_seen"),
        "web_issues_raw": lead.get("web_issues"),
        "messages": lead.get("messages", []),
        "call_log": lead.get("call_log", []),
    }


# --- the tree ------------------------------------------------------------
# Registered before /{place_id}: FastAPI matches routes in declaration order,
# and "tree" is a perfectly good place_id as far as a path parameter knows.

@router.get("/tree")
def lead_tree() -> dict:
    """Cities, their categories, and the counts on the tabs and headers."""
    db = connect(DB_PATH)
    try:
        cities = tree(db)
    finally:
        db.close()
    # The states that actually have leads, in lead order. Built from the same
    # rows rather than from the full 36 - a picker offering Ladakh when
    # nothing there has been scraped is a picker of dead ends.
    by_state: dict[str, int] = {}
    for city in cities:
        if city.get("state"):
            by_state[city["state"]] = by_state.get(city["state"], 0) + city["total"]

    return {
        "cities": cities,
        "total": sum(c["total"] for c in cities),
        "states": [{"state": s, "total": n} for s, n in
                   sorted(by_state.items(), key=lambda kv: -kv[1])],
        # What "prospect" means, said once, so the UI's legend can't drift
        # from the SQL that produced the number.
        "weak_web": sorted(WEAK_WEB),
    }


# --- the list ------------------------------------------------------------

@router.get("")
def list_leads(
    city: str | None = None,
    state: str | None = Query(None, description="Every configured city under "
                                                "it. Ignored when city is set"),
    category: str | None = None,
    web: str | None = Query(None, description="prospect | has_site | a web_status"),
    status: str | None = Query(None, description="outreach status, 'new' included"),
    q: str | None = None,
    contactable: bool = False,
    archived: bool = Query(False, description="Show only archived leads"),
    call: str | None = Query(None, description="uncalled | called | due | "
                                               "a call disposition"),
    sort: str = "priority",
    page: int = Query(1, ge=1),
    per_page: int = Query(200, ge=1, le=500),
) -> dict:
    """Leads matching the filters, ranked, one page at a time.

    No filter is applied that the caller didn't ask for. In particular the
    60 leads with no phone number are here unless `contactable=true` - the
    browser's job is to show what was scraped, not to have opinions.
    Archived leads are the one exception: hidden unless `archived=true` is
    asked for explicitly, because that is the whole point of archiving one.
    """
    if sort not in SORTS:
        raise HTTPException(422, f"Unknown sort '{sort}'. "
                                 f"One of: {', '.join(SORTS)}")
    db = connect(DB_PATH)
    try:
        found = search(db, city=city, state=state, category=category, web=web,
                       status=status, q=q, contactable=contactable,
                       archived=archived, call=call, sort=sort,
                       page=page, per_page=per_page)
    finally:
        db.close()
    return {**found, "leads": [summary(lead) for lead in found["leads"]]}


# --- one lead ------------------------------------------------------------

@router.get("/{place_id}")
def lead_detail(place_id: str) -> dict:
    db = connect(DB_PATH)
    try:
        lead = detail(db, place_id)
    finally:
        db.close()
    if not lead:
        raise HTTPException(404, "No such lead")
    return full(lead)


def _lead_or_404(place_id: str) -> dict:
    db = connect(DB_PATH)
    try:
        lead = by_place_id(db, place_id)
    finally:
        db.close()
    if not lead:
        raise HTTPException(404, "No such lead")
    return lead


class LinkIn(BaseModel):
    message: str = Field(min_length=1)


@router.post("/{place_id}/links")
def build_links(place_id: str, body: LinkIn) -> dict:
    """Every scheme, always. Which one opens WhatsApp with the text already in
    the box is a property of the machine, so the UI gets all of them and the
    answer becomes the default."""
    lead = _lead_or_404(place_id)
    built = deep_links.all_schemes(lead["phone_display"], body.message)
    if not built["whatsapp"]:
        raise HTTPException(422, "This lead has no usable phone number")
    return built


# --- the four that change something --------------------------------------
# Each one opens its own connection, calls outreach.py, and hands back the
# lead's new state so the caller never has to guess what it became.

def _writing():
    return connect(DB_PATH)


class DraftIn(BaseModel):
    # english | hinglish | hindi. Omitted means the configured default, so a
    # caller that doesn't care about language doesn't have to send a body.
    language: str | None = None


@router.post("/{place_id}/draft")
def draft(place_id: str, body: DraftIn | None = None) -> dict:
    """Write this lead's next message and keep it.

    Which touch it is comes from how many have already gone out, so a lead on
    its second follow-up gets the second angle without the page having to say
    so. Calling this again replaces the draft - regenerating is free, and a
    message you didn't send should leave no trace. Nothing calls this on its
    own: a message is written when you press the button, never because you
    looked at a lead.
    """
    db = _writing()
    try:
        stored = outreach.draft_for(db, place_id,
                                    lang=body.language if body else None)
        return {"message": stored["body"], "touch": stored["touch"],
                "model": stored.get("model"), "lang": stored.get("lang"),
                "state": outreach.state(db, place_id)}
    except outreach.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    except LLMError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    finally:
        db.close()


class SentIn(BaseModel):
    # What was in the box when you pressed send, which is not necessarily what
    # the draft said - editing it is the point of having a box.
    message: str = Field(min_length=1)
    # A second message to a business you already messaged today - a correction,
    # usually. It goes into the history and counts against the cap, but it is
    # not message 2 of 3: it must not consume a touch or push the follow-up
    # date out by three days.
    correction: bool = False


@router.post("/{place_id}/sent")
def sent(place_id: str, body: SentIn) -> dict:
    """Record that you sent this. Nothing here sends anything, ever."""
    db = _writing()
    try:
        return outreach.record_sent(db, place_id, body.message,
                                    advance=not body.correction)
    except outreach.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()


@router.post("/{place_id}/skip")
def skip(place_id: str) -> dict:
    """Not today. The status doesn't move - tomorrow's queue offers it again."""
    db = _writing()
    try:
        return outreach.record_skipped(db, place_id)
    finally:
        db.close()


class ReplyIn(BaseModel):
    # What they actually wrote, pasted out of WhatsApp.
    text: str = Field(min_length=1)
    # The label you confirmed, or nothing. Never filled in by the server from
    # a classification: the model proposes on /api/replies/classify and you
    # decide here, because three of the labels end a lead permanently.
    label: str | None = None
    note: str = ""


@router.post("/{place_id}/reply")
def reply(place_id: str, body: ReplyIn) -> dict:
    """Log what came back. The reply is always stored and the cadence always
    stops; the outcome is applied only if you sent a label with it."""
    db = _writing()
    try:
        return outreach.record_reply(db, place_id, body.text,
                                     label=body.label, note=body.note)
    except outreach.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()


class OutcomeIn(BaseModel):
    outcome: str = Field(min_length=1)
    note: str = ""


@router.post("/{place_id}/outcome")
def outcome(place_id: str, body: OutcomeIn) -> dict:
    """What came of it. Three of the six write a CSV the next scrape reads
    back, so this is the only endpoint here that reaches outside the database.
    The response says whether the row was actually appended."""
    db = _writing()
    try:
        return outreach.record_outcome(db, place_id, body.outcome,
                                       note=body.note)
    except outreach.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()


class ArchiveIn(BaseModel):
    archived: bool = True


@router.post("/{place_id}/archive")
def archive(place_id: str, body: ArchiveIn) -> dict:
    """Set aside for later, or bring back. Cockpit-only visibility - nothing
    about the lead's outreach status or the CSVs changes either way."""
    db = _writing()
    try:
        return outreach.set_archived(db, place_id, body.archived)
    finally:
        db.close()


class DeleteIn(BaseModel):
    note: str = ""


@router.post("/{place_id}/delete")
def delete(place_id: str, body: DeleteIn) -> dict:
    """Not worth pursuing, period. Marks it dnc, writes donotcall.csv, and
    archives it - the permanent version of the button above."""
    db = _writing()
    try:
        return outreach.delete_lead(db, place_id, note=body.note)
    except outreach.NotAllowed as exc:
        raise HTTPException(409, str(exc)) from exc
    finally:
        db.close()
