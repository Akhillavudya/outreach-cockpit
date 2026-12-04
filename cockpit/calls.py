"""The cold-calling ledger: what happened on the phone, and how many dials.

The rest of the cockpit counts messages, because for six phases WhatsApp was
the only channel. The phone came first in practice and left no trace at all -
an afternoon spent reading forty numbers out loud was, to this database, an
afternoon in which nothing happened.

So: one row per dial, in `calls`. Four dispositions, which are the four things
that actually come out of a cold call to a local business.

Three rules hold the whole thing up.

**The newest row is the lead's call state.** Nothing here is ever updated in
place. You logged "not picked" and meant "not interested"? Log the right one,
or delete the last row - `undo`. That means the history is a history rather
than a field that has been overwritten four times, and "how many dials today"
is `COUNT(*)`, which is a number you can check by hand.

**A dial is a dial.** Every disposition counts as one, `not_picked` included.
That is the point: the tally that says whether the afternoon happened must not
quietly drop the calls nobody answered, which are most of them.

**`not_interested` crosses the lead out; it does not delete it.** The row
stays, the table shows it struck through, and it stops being offered for
WhatsApp - see `queue._ELIGIBLE`. What it deliberately does NOT do is write
`donotcall.csv` or move the outreach status, because both of those outlive
this database and one of them is read back by every future scrape. Pressing
"delete" in the Leads table is still how you do that, and it still asks first.

This module writes `calls` and `call_targets`, and nothing else. The one
transition that touches outreach state - there isn't one yet - would have to
go through `outreach.py`, which remains the only writer of that.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

from .config import FIELDS, LEADS_TABLE, settings, work_day

# `db.py` puts the joins below on every browsing query, so it imports this
# module - which means this one cannot import it back at module scope. The
# two functions that need a lead shaped the cockpit's way import it at call
# time; everything above them is SQL text and policy and needs nothing.


class NotAllowed(Exception):
    """A call log that would be wrong to write. The message is for a person."""


# --------------------------------------------------------------------------
# The four dispositions
#
# Deliberately short. A picker with eleven options on it is a picker you stop
# reading, and every extra one has to be a real fork in what you do next.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Disposition:
    key: str
    label: str          # what the button says
    tally: str          # what the dashboard calls this column
    # True when the call reached a person who is worth another minute. Only
    # `permission` is: a callback is a maybe with a date on it, which is a
    # different thing and gets its own tile.
    interested: bool = False
    # True when logging this strikes the lead out of the table and off the
    # WhatsApp queue.
    crosses: bool = False
    # True when the disposition is meaningless without a date.
    needs_date: bool = False
    hint: str = ""


DISPOSITIONS: dict[str, Disposition] = {
    "callback": Disposition(
        "callback", "callback", "callbacks", needs_date=True,
        hint="They asked you to ring back. Pick when."),
    "permission": Disposition(
        "permission", "whatsapp ok", "interested", interested=True,
        hint="They said yes to being sent something on WhatsApp - "
             "this is the interested column."),
    "not_picked": Disposition(
        "not_picked", "not picked", "not picked",
        hint="Rang out, busy, or switched off. Still a dial."),
    "not_interested": Disposition(
        "not_interested", "not interested", "not interested", crosses=True,
        hint="Crosses the lead out and stops WhatsApp offering it. "
             "The row stays - nothing is deleted and no CSV is written."),
}

# The order the buttons are offered in: the two that mean the call went
# somewhere first, then the two that end it.
ORDER = ("callback", "permission", "not_picked", "not_interested")

# What a dial is. Every disposition, which is the whole point.
DIALS = ORDER

# The one that strikes a lead out, named so the SQL below and `queue.py` can
# both refer to it without spelling it twice.
CROSSED = "not_interested"


def disposition(key: str) -> Disposition | None:
    return DISPOSITIONS.get((key or "").strip().lower())


def catalogue() -> list[dict]:
    """The buttons, for the UI. One source, so a label cannot drift from the
    thing it writes."""
    return [
        {"key": d.key, "label": d.label, "tally": d.tally,
         "interested": d.interested, "crosses": d.crosses,
         "needs_date": d.needs_date, "hint": d.hint}
        for d in (DISPOSITIONS[k] for k in ORDER)
    ]


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    """The outreach day, not the calendar date. Calls run into the evening the
    same way messages do, and a day that rolled over at midnight would split
    one sitting's tally in two - see `config.work_day`."""
    return work_day()


def _clean_date(value: str | None) -> str | None:
    """A callback time, normalised, or a refusal.

    Accepts what an `<input type="datetime-local">` sends (`2026-08-27T15:30`)
    and what a plain date input sends (`2026-08-27`), because both are
    reasonable things for a browser to hand over and neither is worth a
    round trip to find out.
    """
    text = (value or "").strip()
    if not text:
        return None
    try:
        if len(text) == 10:
            return dt.date.fromisoformat(text).isoformat()
        return dt.datetime.fromisoformat(text).isoformat(timespec="minutes")
    except ValueError as exc:
        raise NotAllowed(f"'{value}' isn't a date I can read.") from exc


# --------------------------------------------------------------------------
# Writing one
# --------------------------------------------------------------------------

def _lead_row(db: sqlite3.Connection, place_id: str) -> sqlite3.Row:
    row = db.execute(
        f"SELECT * FROM {LEADS_TABLE} WHERE {FIELDS['place_id']} = ?",
        (place_id,)).fetchone()
    if not row:
        raise NotAllowed(f"No lead with place_id {place_id}")
    return row


def log(db: sqlite3.Connection, place_id: str, key: str, *,
        callback_at: str | None = None, note: str = "",
        day: str | None = None) -> dict:
    """Record one dial and what came of it.

    Always an INSERT. Logging the same disposition twice records two dials,
    which is right - you did ring twice - and is why the mis-click fix is
    `undo`, not a silent overwrite.
    """
    rule = disposition(key)
    if not rule:
        raise NotAllowed(
            f"Unknown call outcome '{key}'. One of: {', '.join(ORDER)}")

    _lead_row(db, place_id)          # 404 rather than a dangling call row

    when = _clean_date(callback_at) if rule.key == "callback" else None
    if rule.needs_date and not when:
        raise NotAllowed(
            "A callback needs a date - that is the whole difference between "
            "it and a note saying they were busy.")

    with db:
        db.execute(
            """INSERT INTO calls (place_id, day, outcome, callback_at, note,
                                  created_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
            (place_id, day or _today(), rule.key, when,
             (note or "").strip() or None, _now()))
    return state(db, place_id)


def undo(db: sqlite3.Connection, place_id: str) -> dict:
    """Delete this lead's most recent call row.

    The only DELETE in the module, and it exists because the alternative to a
    one-press undo is a lead permanently struck through by a fat finger. It
    removes exactly one row, so pressing it twice walks two calls back rather
    than clearing the history.
    """
    row = db.execute(
        "SELECT id FROM calls WHERE place_id = ? ORDER BY id DESC LIMIT 1",
        (place_id,)).fetchone()
    if not row:
        raise NotAllowed("No calls logged against this lead.")
    with db:
        db.execute("DELETE FROM calls WHERE id = ?", (row[0],))
    return state(db, place_id)


# --------------------------------------------------------------------------
# Reading one
# --------------------------------------------------------------------------

# The newest call per lead, as a pair of joins, expecting the leads table
# aliased `l`. Public because `db.py` puts it on every browsing query and
# `queue.py` reads the same fragment's verdict to decide eligibility - two
# hand-written copies of "what the last call said" is exactly how a lead
# struck out on one page reappears on another.
LATEST_JOIN = f"""
    LEFT JOIN (SELECT place_id, COUNT(*) AS n, MAX(id) AS last_id
                 FROM calls GROUP BY place_id) cc
           ON cc.place_id = l.{FIELDS['place_id']}
    LEFT JOIN calls lc ON lc.id = cc.last_id
"""

LATEST_COLS = """
    COALESCE(cc.n, 0)  AS dials,
    lc.outcome         AS last_call,
    lc.created_at      AS last_call_at,
    lc.callback_at     AS callback_at,
    lc.note            AS last_call_note
"""

# "The last thing this lead's phone said was no", as a standalone predicate
# for a query that has not joined the above. Correlated on purpose: it goes
# inside `queue._ELIGIBLE`, which is a WHERE clause with no room for a join.
CROSSED_SQL = f"""
    COALESCE((SELECT c.outcome FROM calls c
               WHERE c.place_id = l.{FIELDS['place_id']}
               ORDER BY c.id DESC LIMIT 1), '') = '{CROSSED}'
"""

DEFAULT_STATE = {
    "dials": 0, "last": None, "last_at": None, "callback_at": None,
    "note": None, "crossed": False, "interested": False,
}


def to_calls(row: sqlite3.Row) -> dict:
    """The call half of a joined row. Always the same shape, even for a lead
    nobody has rung - the UI should not have to handle two."""
    keys = row.keys()
    if "dials" not in keys:
        return dict(DEFAULT_STATE)
    last = row["last_call"]
    rule = disposition(last) if last else None
    return {
        "dials": row["dials"] or 0,
        "last": last,
        "last_at": row["last_call_at"],
        # Only ever set on a `callback` row, so this is null the moment a
        # later call says something else happened.
        "callback_at": row["callback_at"],
        "note": row["last_call_note"],
        "crossed": bool(rule and rule.crosses),
        "interested": bool(rule and rule.interested),
    }


def state(db: sqlite3.Connection, place_id: str) -> dict:
    """One lead's call state, read back the same way the tables read it."""
    row = db.execute(
        f"SELECT l.{FIELDS['place_id']} AS pid, {LATEST_COLS} "
        f"  FROM {LEADS_TABLE} l {LATEST_JOIN} "
        f" WHERE l.{FIELDS['place_id']} = ?", (place_id,)).fetchone()
    return to_calls(row) if row else dict(DEFAULT_STATE)


def history(db: sqlite3.Connection, place_id: str,
            limit: int = 50) -> list[dict]:
    """Every dial against this lead, newest first."""
    return [dict(r) for r in db.execute(
        """SELECT id, day, outcome, callback_at, note, created_at
             FROM calls WHERE place_id = ?
            ORDER BY id DESC LIMIT ?""", (place_id, int(limit)))]


# --------------------------------------------------------------------------
# Counting them
#
# Every function below is one statement over `calls`, so each number on the
# dashboard is a `COUNT(*)` somebody could have written by hand - which is
# what `tests/test_stats.py` then makes them do.
# --------------------------------------------------------------------------

def _zero() -> dict:
    return {"dials": 0, **{k: 0 for k in ORDER}}


def tally(db: sqlite3.Connection, *, since: str | None = None,
          until: str | None = None) -> dict:
    """Dials and their dispositions over a range of outreach days.

    Half-open, `[since, until)`, like every other range in this codebase: a
    week bounded at one end counts a row dated into the future for ever.
    """
    where, params = [], []
    if since:
        where.append("day >= ?")
        params.append(since)
    if until:
        where.append("day < ?")
        params.append(until)
    clause = f" WHERE {' AND '.join(where)}" if where else ""

    out = _zero()
    for row in db.execute(
            f"SELECT outcome, COUNT(*) AS n FROM calls{clause} GROUP BY 1",
            params):
        # An unrecognised disposition is added to the dial count and shown
        # rather than dropped: if something ever writes one, the dashboard
        # should be where you find out.
        out[row["outcome"]] = out.get(row["outcome"], 0) + row["n"]
        out["dials"] += row["n"]
    return out


def day_tally(db: sqlite3.Connection, day: str | None = None) -> dict:
    """One outreach day. The headline row of the dashboard."""
    day = day or _today()
    end = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    return {"day": day, **tally(db, since=day, until=end)}


def daily(db: sqlite3.Connection, days: int = 14,
          day: str | None = None) -> list[dict]:
    """The last `days` outreach days, oldest first, with the quiet ones at zero.

    The empty days are filled in here rather than in SQL, because a chart with
    a day missing reads as a busy day rather than as a day off.
    """
    day = day or _today()
    last = dt.date.fromisoformat(day)
    first = last - dt.timedelta(days=max(1, days) - 1)

    found: dict[str, dict] = {}
    for row in db.execute(
            "SELECT day, outcome, COUNT(*) AS n FROM calls "
            " WHERE day >= ? AND day <= ? GROUP BY 1, 2",
            (first.isoformat(), last.isoformat())):
        bucket = found.setdefault(row["day"], _zero())
        bucket[row["outcome"]] = bucket.get(row["outcome"], 0) + row["n"]
        bucket["dials"] += row["n"]

    return [{"day": (first + dt.timedelta(days=i)).isoformat(),
             **found.get((first + dt.timedelta(days=i)).isoformat(), _zero())}
            for i in range(max(1, days))]


def by_city(db: sqlite3.Connection, day: str | None = None) -> list[dict]:
    """One row per city: the dialling done there, and how much is left.

    This is the phone's answer to `stats.by_city`, and it exists because
    "1,400 dials" tells you the afternoons happened while telling you nothing
    about where. Guwahati at 454 leads and Cherrapunji at 16 are not the same
    piece of work, and a single total hides which of them you have finished.

    Two statements, joined in Python rather than in SQL:

    - the calls, grouped by the city of the lead each one was against;
    - the leads, grouped by city, for how many are callable and how many of
      those have been rung at all.

    Two, because they count different things. The first counts **dials** -
    ringing one owner three times is three, the same as everywhere else the
    word appears. The second counts **businesses**, so `left` is numbers you
    have not tried, not calls you have not made. Merging them into one query
    would have needed a DISTINCT on one half and not the other, which is
    precisely the sort of statement nobody can check by hand.

    `today` rides along per city so the card can say whether this afternoon
    happened *here*, which is the only version of that question worth asking
    once you are working three cities at once.
    """
    from .db import CONTACTABLE
    day = day or _today()
    city = FIELDS["city"]

    rows: dict[str, dict] = {}

    # 1. The dials. Grouped by the lead's city, so a call is counted where
    #    the business is - there is no city on a `calls` row and there should
    #    not be one: it would be a second copy of a fact `leads` already holds.
    for row in db.execute(
            f"""SELECT l.{city}                       AS city,
                       c.outcome                      AS outcome,
                       COUNT(*)                       AS n,
                       SUM(c.day = ?)                 AS today
                  FROM calls c
                  JOIN {LEADS_TABLE} l ON l.{FIELDS['place_id']} = c.place_id
                 GROUP BY 1, 2""", (day,)):
        bucket = rows.setdefault(row["city"], {"city": row["city"], **_zero(),
                                               "today": 0})
        bucket[row["outcome"]] = bucket.get(row["outcome"], 0) + row["n"]
        bucket["dials"] += row["n"]
        bucket["today"] += row["today"] or 0

    # 2. The pool. Every city with leads appears, including the ones nobody
    #    has rung yet - a city missing from this list would read as a city
    #    with no leads rather than as the next one to start on.
    for row in db.execute(
            f"""SELECT l.{city}                                        AS city,
                       COUNT(*)                                        AS leads,
                       SUM(CASE WHEN {CONTACTABLE} THEN 1 ELSE 0 END)  AS callable,
                       SUM(CASE WHEN {CONTACTABLE} AND EXISTS
                                (SELECT 1 FROM calls c
                                  WHERE c.place_id = l.{FIELDS['place_id']})
                                THEN 1 ELSE 0 END)                     AS called,
                       SUM(CASE WHEN {CROSSED_SQL} THEN 1 ELSE 0 END)  AS crossed
                  FROM {LEADS_TABLE} l
                 GROUP BY 1"""):
        bucket = rows.setdefault(row["city"], {"city": row["city"], **_zero(),
                                               "today": 0})
        callable_ = row["callable"] or 0
        called = row["called"] or 0
        bucket.update({
            "leads": row["leads"] or 0,
            "callable": callable_,
            "called": called,
            "left": max(0, callable_ - called),
            "crossed": row["crossed"] or 0,
        })

    # A city that has calls but somehow no leads cannot happen - the join in
    # the first query is on `leads` - but the pool keys are filled in anyway
    # so every row has the same shape and the UI never reads undefined.
    for bucket in rows.values():
        for key in ("leads", "callable", "called", "left", "crossed"):
            bucket.setdefault(key, 0)

    # Most dialled first, then the biggest pool, then alphabetically: the top
    # of the list is where the work has been and the bottom is where it has
    # not, which is the order you read it in.
    return sorted(rows.values(),
                  key=lambda c: (-c["dials"], -c["callable"], c["city"]))


def due(db: sqlite3.Connection, day: str | None = None,
        limit: int = 50) -> list[dict]:
    """Callbacks that have come due, soonest first.

    A callback counts as due once its date is today or earlier - the time on
    it is what you promised, not a lock, and a 3pm callback you are looking at
    at 4pm is exactly the one you want at the top of the page.

    Only the newest call per lead is considered, because that is the rule
    everywhere else: ring a lead again after scheduling a callback and the
    callback is superseded by whatever happened on that second call.
    """
    from . import notes as lead_notes
    from .db import CONTACTABLE, to_lead
    day = day or _today()
    rows = db.execute(
        f"""SELECT l.*, {LATEST_COLS}, {lead_notes.COLS}
              FROM {LEADS_TABLE} l {LATEST_JOIN} {lead_notes.JOIN}
             WHERE lc.outcome = 'callback'
               AND lc.callback_at IS NOT NULL
               AND date(lc.callback_at) <= date(?)
               AND {CONTACTABLE}
             ORDER BY lc.callback_at
             LIMIT ?""", (day, int(limit))).fetchall()

    out = []
    for row in rows:
        lead = to_lead(row)
        lead["calls"] = to_calls(row)
        # "Ring after 4pm only" is exactly the thing you want on the card
        # that is telling you to ring them now.
        lead["note"] = lead_notes.to_note(row)
        out.append(lead)
    return out


def scheduled(db: sqlite3.Connection, day: str | None = None) -> dict:
    """How many callbacks are outstanding, and how many of those are due.

    Both numbers, because "four callbacks booked" and "two of them were for
    yesterday" are different facts and only one of them is urgent.
    """
    from .db import CONTACTABLE, to_lead
    day = day or _today()
    row = db.execute(
        f"""SELECT COUNT(*)                                        AS booked,
                   SUM(date(lc.callback_at) <= date(?))            AS due
              FROM {LEADS_TABLE} l {LATEST_JOIN}
             WHERE lc.outcome = 'callback' AND lc.callback_at IS NOT NULL
               AND {CONTACTABLE}""", (day,)).fetchone()
    return {"booked": row["booked"] or 0, "due": row["due"] or 0}


# --------------------------------------------------------------------------
# The day's target
#
# The number the header counts towards. Worth being precise about what it is
# not: `daily_cap` is a ceiling the send loop enforces and refuses to cross,
# and it is computed - ramp, health hold, the lot. This is the opposite. You
# type it, nothing checks it, nothing stops at it, and beating it is a good
# afternoon rather than an error.
#
# Stored per day rather than as one setting, because a Saturday afternoon and
# a Tuesday after work are not the same afternoon. A day nobody set a target
# for falls back to the `dial_target` knob, so the common case writes nothing.
# --------------------------------------------------------------------------

TARGET_MIN = 1
TARGET_MAX = 500


def default_target() -> int:
    """What a day aims at when nobody has said otherwise."""
    try:
        n = int(settings().get("dial_target", 40))
    except (TypeError, ValueError):
        return 40
    return max(TARGET_MIN, min(TARGET_MAX, n))


def _clean_day(day: str | None) -> str:
    """A day I can key a row on, or a sentence saying why not."""
    if not day:
        return _today()
    try:
        return dt.date.fromisoformat(str(day).strip()).isoformat()
    except ValueError as exc:
        raise NotAllowed(f"{day!r} is not a date I can read - "
                         f"it wants YYYY-MM-DD.") from exc


def target_for(db: sqlite3.Connection, day: str | None = None) -> dict:
    """The day's target and how far through it you are.

    `source` says whether you chose this or it came from the knob, which is
    what lets the header show a target you set differently from one it
    assumed. `left` floors at zero: forty-two dials against a target of forty
    is two over, not minus two to go.
    """
    day = _clean_day(day)
    row = db.execute(
        "SELECT target, updated_at FROM call_targets WHERE day = ?",
        (day,)).fetchone()
    fallback = default_target()
    target = int(row["target"]) if row else fallback
    dials = day_tally(db, day)["dials"]
    return {"day": day,
            "target": target,
            "dials": dials,
            "left": max(0, target - dials),
            "hit": dials >= target,
            "source": "set" if row else "default",
            "default": fallback,
            "set_at": row["updated_at"] if row else None}


def set_target(db: sqlite3.Connection, target: int | str,
               day: str | None = None) -> dict:
    """Choose what today is aiming at. Upsert - one row per day, always."""
    day = _clean_day(day)
    try:
        n = int(str(target).strip())
    except (TypeError, ValueError) as exc:
        raise NotAllowed("A target is a number of dials.") from exc
    if not TARGET_MIN <= n <= TARGET_MAX:
        raise NotAllowed(f"Pick a target between {TARGET_MIN} and "
                         f"{TARGET_MAX} dials - {n} isn't an afternoon.")
    with db:
        db.execute(
            """INSERT INTO call_targets (day, target, updated_at)
                    VALUES (?, ?, ?)
               ON CONFLICT(day) DO UPDATE SET target     = excluded.target,
                                              updated_at = excluded.updated_at""",
            (day, n, _now()))
    return target_for(db, day)


def clear_target(db: sqlite3.Connection, day: str | None = None) -> dict:
    """Drop the day's own target and go back to the knob.

    Deletes the row rather than writing the default into it, so changing
    `dial_target` in config.yaml moves every day that never disagreed.
    """
    day = _clean_day(day)
    with db:
        db.execute("DELETE FROM call_targets WHERE day = ?", (day,))
    return target_for(db, day)
