"""The dashboard's arithmetic. Reads only.

Phase F is judged on one thing: every number on the dashboard has to reconcile
against a query you could have written by hand. So each function here is one
statement over one table pair, and `tests/test_stats.py` recomputes all of
them a second time - written out separately, not refactored into a shared
helper - and fails if the two ever disagree.

Two rules keep it honest.

**Nothing is restated.** The cap, the ramp and the block+negative rate come
from `queue.py`, not from a second copy of the arithmetic here; a dashboard
that shows a different health rate than the one freezing your ramp is worse
than no dashboard. "Prospect" and "contactable" come from `db.py`'s fragments
for the same reason.

**People are counted, not messages.** Three touches to one annoyed owner is
one business. Every count in this module that says "businesses" is a
`COUNT(DISTINCT place_id)` or a row of `leads`, never a row of `messages` -
and the two places that really do count messages say `sent` and mean it.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from . import calls as call_log, followups, queue as day_queue
from .config import FIELDS, LEADS_TABLE, day_shift_sql, work_day
from .db import CONTACTABLE, WEAK_IN, WEAK_WEB_SQL, state_map

# The funnel, in order. Every one is listed even at zero: a status missing
# from the pipeline reads as "not a thing that can happen", which is wrong.
STATUSES = ("new", "queued", "sent", "replied", "won", "cold", "dnc")

# How many weeks the series covers. Eight is two months - long enough to see
# the ramp working, short enough to read at a glance on a phone.
WEEKS = 8

# How many days the calling series covers. Days rather than weeks, because
# calling is a daily habit and the question it answers is "did I sit down and
# dial yesterday", which a weekly bucket cannot tell you. Fourteen fits a
# phone at one bar per day and is two working fortnights of evidence.
CALL_DAYS = 14

_JOIN = (f"FROM {LEADS_TABLE} l "
         f"LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}")

# A business that has written back at least once, as a correlated EXISTS.
# Per business by construction - a lead with four inbound messages is one.
_HAS_REPLIED = (f"EXISTS (SELECT 1 FROM messages m "
                f"WHERE m.place_id = l.{FIELDS['place_id']} "
                f"AND m.direction = 'in')")

_POSITIVE_IN = ", ".join("?" * len(followups.POSITIVE))

# "the last thing this lead's phone said was no", from `calls.py` rather than
# written again - the Leads table strikes a row out on this exact predicate
# and the queue refuses to offer it on the same one.
_CROSSED = call_log.CROSSED_SQL


def today() -> str:
    """The outreach day, the same one the queue and the cap use. A dashboard
    that rolls over at midnight while the send loop rolls over at 5am would
    show yesterday's evening as two different days depending on which page
    you were looking at."""
    return work_day()


def week_start(day: dt.date | None = None) -> str:
    """The Monday of `day`'s week.

    Monday because that is when the ramp steps and when a week of outreach
    actually starts; a "this week" that resets on Sunday afternoon would put
    Friday's win in last week's tile.
    """
    day = day or dt.date.fromisoformat(work_day())
    return (day - dt.timedelta(days=day.weekday())).isoformat()


# --------------------------------------------------------------------------
# The pool
# --------------------------------------------------------------------------

def totals(db: sqlite3.Connection) -> dict:
    """What is in the database at all, before anyone worked any of it.

    `archived` is reported beside the rest rather than subtracted from it:
    archiving is a visibility switch in the Leads table, not a state a lead
    is in, and a total that quietly shrank when you set six aside is a total
    you cannot check against `SELECT COUNT(*) FROM leads`.
    """
    row = db.execute(f"""
        SELECT COUNT(*)                                            AS leads,
               SUM(CASE WHEN {CONTACTABLE} THEN 1 ELSE 0 END)      AS contactable,
               SUM(COALESCE(l.{FIELDS['web_status']}, '')
                   IN ({WEAK_IN}))                                 AS prospects,
               SUM(CASE WHEN o.archived_at IS NOT NULL
                        THEN 1 ELSE 0 END)                         AS archived,
               SUM(CASE WHEN COALESCE(o.attempt_count, 0) > 0
                        THEN 1 ELSE 0 END)                         AS messaged,
               SUM(CASE WHEN {_HAS_REPLIED} THEN 1 ELSE 0 END)     AS replied
          {_JOIN}
    """, WEAK_WEB_SQL).fetchone()
    return {k: (row[k] or 0) for k in
            ("leads", "contactable", "prospects", "archived", "messaged",
             "replied")}


def pipeline(db: sqlite3.Connection) -> list[dict]:
    """Every lead, by the status its outreach row says it is in.

    Left-joined and COALESCEd, so the count sums to `COUNT(*) FROM leads`
    exactly - the leads nobody has touched are `new`, not missing.
    """
    counts = {status: 0 for status in STATUSES}
    for row in db.execute(f"""
        SELECT COALESCE(o.status, 'new') AS status, COUNT(*) AS n
          {_JOIN} GROUP BY 1
    """):
        # An unrecognised status is shown rather than dropped: if something
        # ever writes one, the dashboard should be where you find out.
        counts[row["status"]] = counts.get(row["status"], 0) + row["n"]
    return [{"status": s, "leads": counts[s]} for s in
            (*STATUSES, *(s for s in counts if s not in STATUSES))]


def by_city(db: sqlite3.Connection) -> list[dict]:
    """One row per city: how many leads, how many worth pitching, how many
    have been messaged, how many wrote back."""
    rows = db.execute(f"""
        SELECT l.{FIELDS['city']}                                  AS city,
               COUNT(*)                                            AS leads,
               SUM(COALESCE(l.{FIELDS['web_status']}, '')
                   IN ({WEAK_IN}))                                 AS prospects,
               SUM(CASE WHEN {CONTACTABLE} THEN 1 ELSE 0 END)      AS contactable,
               SUM(CASE WHEN COALESCE(o.attempt_count, 0) > 0
                        THEN 1 ELSE 0 END)                         AS messaged,
               SUM(CASE WHEN {_HAS_REPLIED} THEN 1 ELSE 0 END)     AS replied,
               SUM(CASE WHEN COALESCE(o.status, 'new') = 'won'
                        THEN 1 ELSE 0 END)                         AS won
          {_JOIN}
         GROUP BY 1
         ORDER BY leads DESC, city
    """, WEAK_WEB_SQL).fetchall()
    # From config.yaml's `states:`, joined at read time - there is no state
    # column in `leads` and there is never going to be one.
    states = state_map()
    return [{**dict(r), "state": states.get(str(r["city"]).casefold())}
            for r in rows]


# --------------------------------------------------------------------------
# The week, and the eight before it
# --------------------------------------------------------------------------

def week(db: sqlite3.Connection, start: str | None = None) -> dict:
    """This week's outreach, counted per business except where it says `sent`.

    `positive` is the tile the plan asks for: businesses that wrote back this
    week and whose reply you labelled positive or won. It reads `messages`
    rather than `outreach.outcome` on purpose - an outcome is the lead's
    current verdict and would move a business into this week the moment you
    changed your mind about it, whereas the label on a pasted reply is dated
    and stays where it happened.

    Bounded at both ends. `>= start` alone meant any row dated into the
    future counted as this week, permanently - and the weekly bars, which are
    bucketed, would have disagreed with the tile above them for as long as
    that row existed.
    """
    start = start or week_start()
    end = (dt.date.fromisoformat(start) + dt.timedelta(days=7)).isoformat()
    shift = day_shift_sql()
    row = db.execute(f"""
        SELECT SUM(direction = 'out')                              AS sent,
               COUNT(DISTINCT CASE WHEN direction = 'out'
                                   THEN place_id END)              AS businesses,
               COUNT(DISTINCT CASE WHEN direction = 'in'
                                   THEN place_id END)              AS replied,
               COUNT(DISTINCT CASE WHEN direction = 'in'
                                    AND classified IN ({_POSITIVE_IN})
                                   THEN place_id END)              AS positive
          FROM messages
         WHERE date(created_at, ?) >= ? AND date(created_at, ?) < ?
    """, (*followups.POSITIVE, shift, start, shift, end)).fetchone()
    return {"start": start, "end": end,
            **{k: (row[k] or 0) for k in
               ("sent", "businesses", "replied", "positive")}}


def weekly(db: sqlite3.Connection, weeks: int = WEEKS,
           day: dt.date | None = None) -> list[dict]:
    """The last `weeks` weeks of activity, oldest first, gaps filled with zeros.

    `date(created_at, 'weekday 0', '-6 days')` is SQLite for "the Monday of
    that week": step forward to Sunday, then back six days. The empty weeks
    are added in Python afterwards, because a bar chart with a week missing
    reads as a busy week rather than a quiet one.
    """
    day = day or dt.date.fromisoformat(work_day())
    first = (dt.date.fromisoformat(week_start(day))
             - dt.timedelta(weeks=max(1, weeks) - 1))
    shift = day_shift_sql()

    found = {r["week"]: r for r in db.execute(f"""
        SELECT date(created_at, ?, 'weekday 0', '-6 days')          AS week,
               SUM(direction = 'out')                              AS sent,
               COUNT(DISTINCT CASE WHEN direction = 'out'
                                   THEN place_id END)              AS businesses,
               COUNT(DISTINCT CASE WHEN direction = 'in'
                                   THEN place_id END)              AS replied,
               COUNT(DISTINCT CASE WHEN direction = 'in'
                                    AND classified IN ({_POSITIVE_IN})
                                   THEN place_id END)              AS positive
          FROM messages
         WHERE date(created_at, ?) >= ?
         GROUP BY 1
    """, (shift, *followups.POSITIVE, shift, first.isoformat()))}

    series = []
    for i in range(max(1, weeks)):
        start = (first + dt.timedelta(weeks=i)).isoformat()
        row = found.get(start)
        series.append({
            "week": start,
            "sent": (row["sent"] or 0) if row else 0,
            "businesses": (row["businesses"] or 0) if row else 0,
            "replied": (row["replied"] or 0) if row else 0,
            "positive": (row["positive"] or 0) if row else 0,
        })
    return series


# --------------------------------------------------------------------------
# The phone
#
# Restated nowhere: every figure here is `calls.tally` or `calls.daily` over
# the `calls` table, which is one GROUP BY apiece. The dashboard is not
# allowed a second opinion about how many times you dialled.
# --------------------------------------------------------------------------

def calling(db: sqlite3.Connection, day: dt.date | None = None,
            days: int = CALL_DAYS) -> dict:
    """Today, this week, all of it, the last fortnight day by day, and where.

    `dials` counts calls, not businesses, and it is the only number in this
    module that counts an event rather than a person - ringing one owner
    three times is three dials, because the thing being measured is the
    afternoon, not the pipeline. Everything under `pool` counts businesses.
    """
    day = day or dt.date.fromisoformat(work_day())
    start = week_start(day)
    end = (dt.date.fromisoformat(start) + dt.timedelta(days=7)).isoformat()
    tomorrow = (day + dt.timedelta(days=1)).isoformat()

    return {
        "day": day.isoformat(),
        "today": call_log.tally(db, since=day.isoformat(), until=tomorrow),
        "week": {"start": start, "end": end,
                 **call_log.tally(db, since=start, until=end)},
        "total": call_log.tally(db),
        "daily": call_log.daily(db, days, day.isoformat()),
        "callbacks": call_log.scheduled(db, day.isoformat()),
        # What the day is aiming at. A target, not a cap - `queue.cap_for`
        # is the ceiling and this is the ambition, and they are separate
        # numbers about separate channels.
        "target": call_log.target_for(db, day.isoformat()),
        "pool": call_pool(db),
        # Where the dialling actually happened. `call_pool` above is this
        # list summed, and `tests/test_stats.py` checks that it is - a
        # per-city breakdown that does not add up to the total is two
        # different claims about the same afternoon.
        "cities": call_log.by_city(db, day.isoformat()),
        # The buttons the Leads table offers, so the dashboard's column
        # headings and the thing that writes them come from one list.
        "dispositions": call_log.catalogue(),
    }


def call_pool(db: sqlite3.Connection) -> dict:
    """How far through the callable list you are, per business.

    `called` is businesses you have dialled at least once, not dials; `left`
    is the ones with a number that you have not. That subtraction is the
    whole reason this is a separate query from the tally above - a day of 40
    dials against 12 businesses says two different things at once.
    """
    row = db.execute(f"""
        SELECT SUM(CASE WHEN {CONTACTABLE} THEN 1 ELSE 0 END)      AS callable,
               SUM(CASE WHEN {CONTACTABLE} AND EXISTS
                        (SELECT 1 FROM calls c
                          WHERE c.place_id = l.{FIELDS['place_id']})
                        THEN 1 ELSE 0 END)                         AS called,
               SUM(CASE WHEN {_CROSSED} THEN 1 ELSE 0 END)         AS crossed
          FROM {LEADS_TABLE} l
    """).fetchone()
    callable_ = row["callable"] or 0
    called = row["called"] or 0
    return {"callable": callable_, "called": called,
            "left": max(0, callable_ - called), "crossed": row["crossed"] or 0}


# --------------------------------------------------------------------------
# Everything, in one request
# --------------------------------------------------------------------------

def overview(db: sqlite3.Connection, weeks: int = WEEKS) -> dict:
    """The whole dashboard. One request, because every tile on it is a fact
    about the same moment and four requests would let them disagree."""
    # The outreach day, not the calendar one, so the dashboard and the Send
    # page never disagree about which day an 01:23 message landed in.
    day = dt.date.fromisoformat(work_day())
    return {
        "day": day.isoformat(),
        "totals": totals(db),
        "pipeline": pipeline(db),
        "cities": by_city(db),
        "week": week(db, week_start(day)),
        "weekly": weekly(db, weeks, day),
        # The phone. First on the page, because it is the channel that
        # actually gets worked first.
        "calls": calling(db, day),
        # Straight from the queue builder - the cap the Send page enforces and
        # the health rate that freezes the ramp, not a second opinion on them.
        "today": day_queue.progress(db, day.isoformat()),
        "cap": day_queue.cap_for(db),
    }
