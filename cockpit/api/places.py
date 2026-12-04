"""The city list, each city's state, and each city's localities.

Thin, like the rest: every decision - what a name may contain, whether a city
is already listed, how a line gets spliced into config.yaml without disturbing
the comments around it - lives in cockpit/places.py. This validates the body,
calls one function, and shapes the reply. The one exception is adding a city:
Gemini is called here, right after the write, because places.py knows nothing
about the LLM and llm.py knows nothing about config.yaml, and something has
to hold both for the length of one request.

409 rather than 400 for a refusal, matching the runs router: the request was
well formed, the answer is no, and the message says why in a sentence.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import places as store
from ..config import DB_PATH
from ..db import city_counts, connect, coverage as read_coverage
from ..llm import LLMError, suggest_localities

router = APIRouter(prefix="/api/places", tags=["places"])


class CityIn(BaseModel):
    city: str = Field(min_length=1, max_length=120)
    # Required, not optional: a city without a state is a city the picker
    # can't group, and a second city of the same name can't be told apart
    # from the first - see cockpit/places.py's module docstring.
    state: str = Field(min_length=1, max_length=60)


class StateIn(BaseModel):
    state: str = Field(min_length=1, max_length=60)


class LocalitiesIn(BaseModel):
    # A list, because filling a new city means pasting one - and ten separate
    # requests would splice config.yaml ten times for one intention.
    names: list[str] = Field(min_length=1, max_length=200)


class ImportIn(BaseModel):
    """A researched state file, as text.

    Text rather than a multipart upload: the file is small, the browser has
    already read it to show the preview, and one JSON body means the paste
    box and the file picker are the same request.
    """
    text: str = Field(min_length=1, max_length=2_000_000)
    # A preview is the same planner run against the same config, writing
    # nothing. A hundred cities is too many to check after the fact.
    dry_run: bool = False


def _listing() -> dict:
    """Every city with its state, its localities, and its lead count, plus
    the fixed list of states the picker offers."""
    db = connect(DB_PATH)
    try:
        counts = city_counts(db)
    finally:
        db.close()
    return {
        "cities": [{**place, "leads": counts.get(place["city"].casefold(), 0)}
                   for place in store.places()],
        "states": list(store.INDIA_STATES),
    }


def _guard(fn, *args):
    try:
        return fn(*args)
    except store.PlacesError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("")
def listing() -> dict:
    return _listing()


# Registered before /{city}, which would otherwise match "coverage".

@router.get("/coverage")
def coverage() -> dict:
    """Where the next few hundred leads actually are.

    A lead count alone can't tell a city that is finished from one that has
    a single locality configured and needs twenty more - and those want
    opposite things done to them.
    """
    db = connect(DB_PATH)
    try:
        cities = read_coverage(db)
    finally:
        db.close()

    # Rolled up by state, because "sweep every city in Assam" is the unit the
    # run queue works in.
    states: dict[str, dict] = {}
    for city in cities:
        name = city.get("state")
        if not name:
            continue
        row = states.setdefault(name, {"state": name, "cities": 0, "leads": 0,
                                       "localities": 0, "prospects": 0})
        row["cities"] += 1
        row["leads"] += city["leads"]
        row["localities"] += city["localities"]
        row["prospects"] += city["prospects"]

    return {
        "cities": cities,
        "states": sorted(states.values(), key=lambda s: -s["leads"]),
        "untagged": [c["city"] for c in cities if not c.get("state")],
    }


@router.post("/import")
def import_file(body: ImportIn) -> dict:
    """Load a whole researched state at once.

    Registered before `/{city}` for the same reason `/coverage` is. Gemini
    is deliberately not called here, unlike `add_city`: the file arrives
    with its localities already researched, and a hundred suggestion calls
    would be a hundred chances to overwrite better ones with worse.

    A dry run returns the plan and touches nothing. The real thing returns
    the plan it actually carried out, plus the new listing - the plan is
    recomputed inside the write lock, so it can differ from the preview if
    the config moved underneath it.
    """
    if body.dry_run:
        return {"plan": _guard(store.plan_import, body.text), "applied": False}
    plan = _guard(store.import_places, body.text)
    return {**_listing(), "plan": plan, "applied": True}


@router.post("", status_code=201)
def add_city(body: CityIn) -> dict:
    city = _guard(store.add_city, body.city, body.state)

    # A freshly added city has no localities, which means one city-wide
    # search - the thing the whole editor exists to get past. Gemini gets one
    # try at a starting list; a failure here (no key, a rate limit, a bad
    # response) leaves the city added with none, exactly as if this call
    # didn't exist. The editor is there either way to fix or fill it in.
    suggested: list[str] = []
    try:
        names = suggest_localities(city, body.state)
    except LLMError:
        names = []
    if names:
        try:
            result = store.add_localities(city, names)
            suggested = result["added"]
        except store.PlacesError:
            pass

    return {**_listing(), "suggested": suggested}


@router.post("/{city}/state")
def set_state(city: str, body: StateIn) -> dict:
    """Tag a city with its state, or change it - for one added before this
    block existed, or one that was tagged wrong."""
    _guard(store.set_state, city, body.state)
    return _listing()


@router.delete("/{city}")
def remove_city(city: str) -> dict:
    """Off the list, not out of the database. The leads scraped under this
    city stay exactly where they are."""
    _guard(store.remove_city, city)
    return _listing()


@router.post("/{city}/localities", status_code=201)
def add_localities(city: str, body: LocalitiesIn) -> dict:
    result = _guard(store.add_localities, city, body.names)
    return {**_listing(), "added": result["added"], "skipped": result["skipped"]}


@router.delete("/{city}/localities")
def remove_locality(city: str, name: str) -> dict:
    """`name` is a query parameter rather than a path segment: locality names
    have spaces in them and a couple have punctuation, and a query string
    carries that without anyone having to think about path encoding."""
    _guard(store.remove_locality, city, name)
    return _listing()
