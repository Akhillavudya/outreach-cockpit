"""The day's work: who to message today, in what order, and how many.

Two rules do most of the deciding.

**Follow-ups outrank new leads.** A business you messaged four days ago and
promised yourself you'd chase is a commitment; a business you have never
contacted is an option. So the day is built as `due follow-ups ++ new leads`
and the new ones fill whatever the cap has left.

**The queue is persisted the moment it is built.** Refreshing the page,
skipping three in a row, or coming back after lunch shows the same list in the
same order. A queue that reshuffles underneath you is a queue you stop
trusting, and then you stop working it.

Nothing here writes outreach state - `outreach.py` does that, and this module
calls it.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from . import calls as call_log
from . import followups, outreach
from .config import (CLIENTS_CSV, DONOTCALL_CSV, FIELDS, LEADS_TABLE,
                     day_shift_sql, settings, work_day)
from .db import SORTS, WEAK_WEB_SQL, by_place_id, to_lead, to_outreach

from src.store import GlobalList

# How many candidates to pull per pass. The CSV and phone-number filters run
# in Python afterwards, so a single fixed slice would quietly return a short
# queue once the do-not-call list got long - the excluded rows were simply
# lost rather than replaced from below. Pages instead, up to MAX_SCANNED.
CANDIDATE_PAGE = 500
MAX_SCANNED = 20_000

# Below this many recent sends the block+negative rate is noise - one wrong
# number out of three sends is 33% and means nothing. The ramp is not frozen
# on that little evidence.
HEALTH_MIN_SENDS = 10


def today() -> str:
    """The outreach day. Rolls over at `day_start_hour`, not at midnight -
    see `config.work_day` for why that matters at 01:23."""
    return work_day()


# --------------------------------------------------------------------------
# Who is eligible at all
# --------------------------------------------------------------------------

# The physical and the permanent, in one place. No phone means no WhatsApp;
# closed means nobody is there; blocked, won, dnc and cold all mean the
# sequence is over; archived means someone set it aside on purpose. `queued`
# is eligible - it means the queue picked this lead up on some earlier day
# and nothing came of it.
#
# The last clause is the phone half. A business that told you on a call it
# isn't interested is struck out of the Leads table, and offering it a cold
# WhatsApp opener the following morning would be the same conversation had
# twice by someone who wasn't listening the first time. It is deliberately
# NOT `donotcall.csv`: that file outlives this database and is read back by
# every future scrape, so it stays something you press "delete" for.
_ELIGIBLE = f"""
        COALESCE(l.{FIELDS['phone_digits']}, '') <> ''
    AND COALESCE(l.{FIELDS['closed']}, 0) = 0
    AND COALESCE(o.block_flag, 0) = 0
    AND COALESCE(o.status, 'new') NOT IN ('won', 'dnc', 'cold')
    AND o.archived_at IS NULL
    AND NOT ({call_log.CROSSED_SQL})
"""

# --------------------------------------------------------------------------
# One owner, one conversation
#
# Everything else in this file is keyed on `place_id`, which is a Google
# listing, not a person. Google genuinely lists one business under several
# place_ids - a salon that is also a spa, a clinic with a second branch entry,
# a chain outlet sharing its landline - and 20 of the first 499 leads scraped
# here share a phone number with another lead. Keyed on place_id alone, that
# is three cold openers to one owner on three different mornings, which is
# how a number gets reported rather than ignored.
#
# So a lead is off limits if its number has already been messaged, or is
# already spoken for on an open list. The CSVs are checked by phone too, but
# only for numbers you have explicitly finished with; this covers the ones
# you are in the middle of.
# --------------------------------------------------------------------------

_PHONE = f"COALESCE(l.{FIELDS['phone_digits']}, '')"

_PHONE_TAKEN = f"""
    {_PHONE} NOT IN (
        SELECT COALESCE(l2.{FIELDS['phone_digits']}, '')
          FROM {LEADS_TABLE} l2
          JOIN outreach o2 ON o2.place_id = l2.{FIELDS['place_id']}
         WHERE COALESCE(l2.{FIELDS['phone_digits']}, '') <> ''
           AND COALESCE(o2.attempt_count, 0) > 0
    )
"""

_PHONE_ON_LIST = f"""
    {_PHONE} NOT IN (
        SELECT COALESCE(l3.{FIELDS['phone_digits']}, '')
          FROM queue_items q3
          JOIN {LEADS_TABLE} l3 ON l3.{FIELDS['place_id']} = q3.place_id
         WHERE q3.day = ? AND q3.state IN ('pending', 'sent')
           AND COALESCE(l3.{FIELDS['phone_digits']}, '') <> ''
    )
"""

_JOIN = (f"FROM {LEADS_TABLE} l "
         f"LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}")

_COLS = """
    COALESCE(o.status, 'new')     AS outreach_status,
    o.outcome                     AS outreach_outcome,
    COALESCE(o.attempt_count, 0)  AS attempts,
    o.last_touch_at               AS last_touch_at,
    o.next_followup_at            AS next_followup_at,
    COALESCE(o.block_flag, 0)     AS block_flag
"""


def _blocklists() -> tuple[GlobalList, GlobalList]:
    """do-not-call and clients, read fresh.

    These are files, not tables, and they are the lead generator's not the
    cockpit's - someone may have pasted a row into donotcall.csv by hand five
    minutes ago. Re-reading two small CSVs per build costs nothing next to
    messaging someone who asked you to stop.
    """
    return GlobalList(DONOTCALL_CSV), GlobalList(CLIENTS_CSV)


def _excluded(lead: dict, lists: tuple[GlobalList, GlobalList]) -> str | None:
    """Why this lead is off limits, or None. The CSVs key on lead_id or on a
    normalised phone number, so a business rescraped under a new place_id is
    still caught."""
    probe = {"lead_id": lead.get("lead_id"), "phone": lead.get("phone_display")}
    if lists[0].contains(probe):
        return "on the do-not-call list"
    if lists[1].contains(probe):
        return "already a client"
    return None


def _candidates(db: sqlite3.Connection, kind: str, day: str,
                exclude: set[str], want: int,
                lists: tuple[GlobalList, GlobalList]) -> list[dict]:
    """Eligible leads of one kind, best first, already filtered against the
    CSVs and against whatever is on today's list."""
    if want <= 0:
        return []

    if kind == "followup":
        # Due today or overdue. The oldest debt first, then priority. No
        # `_PHONE_TAKEN` here - a follow-up is by definition to a number you
        # have already messaged, which is the whole point of it.
        where = ("o.status = 'sent' AND o.next_followup_at IS NOT NULL "
                 "AND o.next_followup_at <= ? "
                 f"AND {_PHONE_ON_LIST}")
        params: list = [day, day]
        order = "o.next_followup_at, " + SORTS["priority"]
    else:
        where = ("COALESCE(o.status, 'new') IN ('new', 'queued') "
                 f"AND {_PHONE_TAKEN} AND {_PHONE_ON_LIST}")
        params = [day]
        order = SORTS["priority"]

    order_params = list(WEAK_WEB_SQL)
    sql = (f"SELECT l.*, {_COLS} {_JOIN} "
           f"WHERE {where} AND {_ELIGIBLE} "
           f"ORDER BY {order}, l.{FIELDS['business_name']} COLLATE NOCASE "
           f"LIMIT ? OFFSET ?")

    # Paged rather than one fixed slice. The CSV check below runs in Python,
    # so a single LIMIT would hand back a short queue the moment the
    # do-not-call list grew past it - the excluded rows dropped out and
    # nothing came up from underneath to replace them.
    picked: list[dict] = []
    seen_phones: set[str] = set()
    offset = 0
    while len(picked) < want and offset < MAX_SCANNED:
        rows = db.execute(
            sql, [*params, *order_params, CANDIDATE_PAGE, offset]).fetchall()
        if not rows:
            break
        offset += len(rows)
        for row in rows:
            if len(picked) >= want:
                break
            lead = to_lead(row)
            if lead["place_id"] in exclude:
                continue
            if _excluded(lead, lists):
                continue
            # Two listings of the same owner inside this one build. The SQL
            # above cannot catch these - neither is on the list yet.
            phone = (lead.get("phone_digits") or "").strip()
            if phone and phone in seen_phones:
                continue
            if phone:
                seen_phones.add(phone)
            lead["outreach"] = to_outreach(row)
            lead["reason"] = kind
            picked.append(lead)
        if len(rows) < CANDIDATE_PAGE:
            break
    return picked


# --------------------------------------------------------------------------
# How many: the cap and its ramp
# --------------------------------------------------------------------------

_BAD_IN = ", ".join("?" * len(followups.BAD))


def health(db: sqlite3.Connection, window: int, days: int | None = None) -> dict:
    """The share of recently worked leads that blocked you or said no.

    Counted per business over the most recent `window` leads that have been
    messaged at least once - not per message, or three touches to one annoyed
    business would count three times.

    Two things this is careful about.

    **It is bounded in time.** "The last 40 businesses" used to mean the last
    40 whenever they happened, so two bad outcomes from March kept dragging
    on a rate meant to describe how this week is going. `days` puts a floor
    under it.

    **It counts dated evidence.** A reply you labelled `negative` is a thing
    that happened on a date and stays where it happened. Reading the lead's
    *current* `outcome` instead meant changing your mind about a lead three
    weeks later moved this week's rate. The outcome column is still consulted
    for the case where you pressed a button without logging a reply - there
    is no inbound message to date, so the row's own `updated_at` dates it -
    because dropping that signal would make the rate read healthier than the
    truth, and this number exists to stop you.
    """
    days = int(days if days is not None else settings()["health_days"])
    since = (dt.date.today() - dt.timedelta(days=max(1, days))).isoformat()

    rows = db.execute(
        f"""SELECT o.place_id,
                   COALESCE(o.block_flag, 0)                       AS blocked,
                   EXISTS (SELECT 1 FROM messages m
                            WHERE m.place_id = o.place_id
                              AND m.direction = 'in'
                              AND m.classified IN ({_BAD_IN})
                              AND date(m.created_at) >= date(?))   AS bad_reply,
                   (o.outcome IN ({_BAD_IN})
                    AND date(COALESCE(o.updated_at, o.last_touch_at))
                        >= date(?))                                AS bad_outcome
              FROM outreach o
             WHERE o.attempt_count > 0
               AND o.last_touch_at IS NOT NULL
               AND date(o.last_touch_at) >= date(?)
             ORDER BY o.last_touch_at DESC
             LIMIT ?""",
        (*followups.BAD, since, *followups.BAD, since, since,
         int(window))).fetchall()

    bad = sum(1 for r in rows
              if r["blocked"] or r["bad_reply"] or r["bad_outcome"])
    return {"window": int(window), "days": days, "sends": len(rows),
            "bad": bad, "rate": (bad / len(rows)) if rows else 0.0}


def cap_for(db: sqlite3.Connection) -> dict:
    """Today's ceiling, and the arithmetic that produced it.

    Everything is returned, not just the number, because a cap that silently
    changed from 30 to 25 is the sort of thing you spend an evening on.
    """
    knobs = settings()
    base = int(knobs["daily_cap"])
    step = int(knobs["ramp_step"])
    ceiling = int(knobs["ramp_ceiling"])
    threshold = float(knobs["health_threshold"])
    gap_days = max(1, int(knobs["ramp_gap_days"]))

    h = health(db, int(knobs["health_window"]), int(knobs["health_days"]))
    shift = day_shift_sql()

    # Weeks you actually sent in, not weeks that elapsed.
    #
    # This used to be (today - your first ever message) / 7, which has nothing
    # to do with whether you worked: send three messages in August, do nothing
    # until October, and it handed you 60/day on a number with no warm-up.
    # That is precisely the pattern the ramp exists to prevent. Counting
    # distinct weeks that contain an outbound message means the ramp is
    # earned, and a long gap resets it rather than rewarding it.
    worked = db.execute(
        "SELECT COUNT(DISTINCT date(created_at, ?, 'weekday 0', '-6 days')) "
        "  FROM messages WHERE direction = 'out'", (shift,)).fetchone()[0] or 0
    last_send = db.execute(
        "SELECT MAX(date(created_at, ?)) FROM messages WHERE direction = 'out'",
        (shift,)).fetchone()[0]

    idle_days = None
    if last_send:
        try:
            idle_days = (dt.date.today() - dt.date.fromisoformat(last_send)).days
        except ValueError:
            idle_days = None

    rested = idle_days is not None and idle_days > gap_days
    # The first week you work is week zero - the cap starts at base and the
    # step is what a *second* healthy week buys you.
    weeks = 0 if rested else max(0, int(worked) - 1)

    held = h["sends"] >= HEALTH_MIN_SENDS and h["rate"] > threshold
    cap = base if held else min(ceiling, base + step * weeks)

    return {
        "cap": cap, "base": base, "step": step, "ceiling": ceiling,
        "weeks": weeks, "weeks_worked": int(worked),
        "idle_days": idle_days, "rested": rested, "gap_days": gap_days,
        "health": {**h, "threshold": threshold, "held": held,
                   "min_sends": HEALTH_MIN_SENDS},
    }


# --------------------------------------------------------------------------
# Building and reading the day
# --------------------------------------------------------------------------

def sent_today(db: sqlite3.Connection, day: str | None = None) -> int:
    """Messages that actually left, in this outreach day.

    **This is what the cap is enforced against**, and it is deliberately read
    from `messages` rather than from `queue_items`. The cap used to count
    queue rows flipped to `sent`, which meant any send whose row didn't flip
    was invisible to it - and at midnight the count restarted at zero in the
    middle of a sitting, so the guard could be walked straight past without
    anyone touching the override. `queue_items` describes the plan;
    `messages` is the record of what happened, and a throttle belongs on the
    second one.
    """
    day = day or today()
    return db.execute(
        "SELECT COUNT(*) FROM messages "
        " WHERE direction = 'out' AND date(created_at, ?) = ?",
        (day_shift_sql(), day)).fetchone()[0] or 0


def progress(db: sqlite3.Connection, day: str) -> dict:
    row = db.execute(
        """SELECT COUNT(*)                AS planned,
                  SUM(state = 'sent')     AS sent,
                  SUM(state = 'skipped')  AS skipped,
                  SUM(state = 'pending')  AS pending,
                  SUM(state = 'expired')  AS expired
             FROM queue_items WHERE day = ?""", (day,)).fetchone()
    return {"planned": row["planned"] or 0, "sent": row["sent"] or 0,
            "skipped": row["skipped"] or 0, "pending": row["pending"] or 0,
            "expired": row["expired"] or 0,
            # The number the cap is judged on. Named apart from `sent` on
            # purpose: they answer different questions, and conflating them
            # is what let a night session send twice its cap.
            "messages_sent": sent_today(db, day)}


def build(db: sqlite3.Connection, day: str | None = None) -> dict:
    """Fill today's list up to the cap, without disturbing what is already on it.

    Called on every visit to the Send page, so it has to be idempotent: rows
    already on today's list keep their position and their state, and this only
    ever appends. That is also what makes it safe to press "top up" after
    skipping five - the ones you skipped stay skipped, and five more arrive at
    the bottom.
    """
    day = day or today()
    # Everything that ages, before anything is chosen: a lead that lapsed
    # overnight must not be offered to you one more time this morning.
    outreach.sweep(db, day)

    info = cap_for(db)
    existing = db.execute(
        "SELECT place_id, position, state FROM queue_items WHERE day = ? "
        "ORDER BY position", (day,)).fetchall()

    have = {r["place_id"] for r in existing}
    # Skipped and expired items don't consume the cap: the cap counts messages
    # you will send, and neither of those is a message you sent.
    active = sum(1 for r in existing if r["state"] not in ("skipped", "expired"))
    # Whichever is further along. `active` is the plan; `messages_sent` is what
    # actually left, and a send that happened outside today's list still spent
    # the day's allowance.
    spent = max(active, sent_today(db, day))
    need = max(0, info["cap"] - spent)

    added: list[dict] = []
    if need:
        lists = _blocklists()
        due = _candidates(db, "followup", day, have, need, lists)
        have |= {c["place_id"] for c in due}
        fresh = _candidates(db, "new", day, have, need - len(due), lists)
        added = due + fresh

    if added:
        start = (existing[-1]["position"] + 1) if existing else 1
        with db:
            db.executemany(
                """INSERT OR IGNORE INTO queue_items
                        (day, place_id, position, reason, state)
                   VALUES (?, ?, ?, ?, 'pending')""",
                [(day, c["place_id"], start + i, c["reason"])
                 for i, c in enumerate(added)])
        outreach.mark_queued(db, [c["place_id"] for c in added])

    return {**snapshot(db, day), "added": len(added), "exhausted": len(added) < need}


# --------------------------------------------------------------------------
# Building the day by hand
#
# `build` is the automatic version - the cap, the ramp, the priority sort.
# This is the other one: you looked through the leads yourself and these are
# the businesses you want to work today, in the order you picked them.
#
# The cap is not enforced here. It is a pacing rule for a list a machine
# chose, and choosing twenty-eight by hand is a decision you made with the
# whole table in front of you; the Send page still shows the cap and still
# makes you tick the override before recording a send past it. What *is*
# enforced is every rule about who must never be messaged - the CSVs, the
# blocks, won and dnc - because none of those are about pacing.
# --------------------------------------------------------------------------

def _same_number(db: sqlite3.Connection, lead: dict, day: str) -> str | None:
    """Another listing of this same phone number, already spoken for.

    Google lists one business under several place_ids, so picking two rows by
    hand can quietly mean two cold openers to one owner. Named in the refusal
    rather than silently dropped - you picked this lead deliberately and
    deserve to know which other row is holding its number.
    """
    phone = (lead.get("phone_digits") or "").strip()
    if not phone:
        return None
    row = db.execute(
        f"""SELECT l.{FIELDS['business_name']} AS name,
                   COALESCE(o.attempt_count, 0) AS attempts,
                   (SELECT 1 FROM queue_items q
                     WHERE q.place_id = l.{FIELDS['place_id']}
                       AND q.day = ? AND q.state IN ('pending', 'sent'))
                                                AS listed
              FROM {LEADS_TABLE} l
              LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}
             WHERE COALESCE(l.{FIELDS['phone_digits']}, '') = ?
               AND l.{FIELDS['place_id']} <> ?
               AND (COALESCE(o.attempt_count, 0) > 0
                    OR EXISTS (SELECT 1 FROM queue_items q2
                                WHERE q2.place_id = l.{FIELDS['place_id']}
                                  AND q2.day = ?
                                  AND q2.state IN ('pending', 'sent')))
             LIMIT 1""",
        (day, phone, lead["place_id"], day)).fetchone()
    if not row:
        return None
    if row["attempts"]:
        return (f"same number as {row['name']}, which you have already "
                f"messaged - one owner, one conversation")
    return f"same number as {row['name']}, already on today's list"


def _why_not(db: sqlite3.Connection, lead: dict,
             lists: tuple[GlobalList, GlobalList],
             day: str | None = None) -> str | None:
    """Why this lead can't go on the list, in a sentence, or None."""
    if not (lead.get("phone_digits") or "").strip():
        return "no phone number, so it can't be messaged at all"
    if lead.get("closed"):
        return "marked permanently closed"
    listed = _excluded(lead, lists)
    if listed:
        return listed
    current = outreach.state(db, lead["place_id"])
    if current["blocked"]:
        return "this number blocked you"
    if current["status"] in followups.NEVER_SEND:
        return f"marked {current['status']}"
    # The phone half of `_ELIGIBLE`, said in words. A hand-pick bypasses the
    # cap on purpose - it does not bypass the reasons a business must not be
    # messaged, and "you rang them and they said no" is one of those.
    if call_log.state(db, lead["place_id"])["crossed"]:
        return ("crossed out on a call - they said they weren't interested. "
                "Undo that call on the lead first if it was a mis-click")
    return _same_number(db, lead, day or today())


def add(db: sqlite3.Connection, place_ids: list[str],
        day: str | None = None) -> dict:
    """Put these leads on today's list, in the order given.

    Appends, like `build` does - anything already on today's list keeps its
    position and its state rather than jumping to the bottom. Refusals come
    back per lead with a reason rather than failing the whole request: a list
    of twelve where one is on do-not-call should add eleven and tell you.
    """
    day = day or today()
    wanted = [p for p in dict.fromkeys(place_ids) if p]      # de-duped, ordered
    if not wanted:
        return {**snapshot(db, day), "added": 0, "refused": []}

    have = {r[0] for r in db.execute(
        "SELECT place_id FROM queue_items WHERE day = ?", (day,))}
    last = db.execute(
        "SELECT COALESCE(MAX(position), 0) FROM queue_items WHERE day = ?",
        (day,)).fetchone()[0]

    lists = _blocklists()
    added: list[str] = []
    refused: list[dict] = []
    for place_id in wanted:
        lead = by_place_id(db, place_id)
        if not lead:
            refused.append({"place_id": place_id, "name": None,
                            "why": "no such lead"})
            continue
        if place_id in have:
            refused.append({"place_id": place_id, "name": lead["business_name"],
                            "why": "already on today's list"})
            continue
        reason = _why_not(db, lead, lists, day)
        if reason:
            refused.append({"place_id": place_id, "name": lead["business_name"],
                            "why": reason})
            continue
        added.append(place_id)

    if added:
        # `manual` rather than `new` or `followup`: the rail says where each
        # item came from, and "I chose this one" is a third answer.
        with db:
            db.executemany(
                """INSERT OR IGNORE INTO queue_items
                        (day, place_id, position, reason, state)
                   VALUES (?, ?, ?, 'manual', 'pending')""",
                [(day, place_id, last + i + 1)
                 for i, place_id in enumerate(added)])
        outreach.mark_queued(db, added)

    return {**snapshot(db, day), "added": len(added), "refused": refused}


def add_one(db: sqlite3.Connection, place_id: str,
            day: str | None = None) -> dict:
    """One lead onto today's list - the button in the Leads table.

    Same rules as `add`; the difference is what "already on today's list"
    means. In a list of twelve it is worth naming, because eleven landed and
    one didn't. For one press of one button it is the state you were asking
    for, so it comes back as success and the page can say so.

    Small on purpose: the caller is a table row, not the Send page, and it
    has no use for the whole day's snapshot.
    """
    day = day or today()
    result = add(db, [place_id], day)
    on_list = db.execute(
        "SELECT 1 FROM queue_items WHERE day = ? AND place_id = ?",
        (day, place_id)).fetchone() is not None
    refused = result["refused"]
    return {
        "on_list": on_list,
        "why": None if on_list else (refused[0]["why"] if refused else None),
    }


def remove(db: sqlite3.Connection, place_id: str,
           day: str | None = None) -> dict:
    """Take one lead off today's list.

    Pending only. Something already sent is a fact about the world, and
    deleting the row that records it would leave `messages` and `queue_items`
    disagreeing - same reason `DELETE /api/queue/today` spares them.
    """
    day = day or today()
    with db:
        cur = db.execute(
            "DELETE FROM queue_items WHERE day = ? AND place_id = ? "
            "AND state != 'sent'", (day, place_id))
        # Off every open list means it is no longer `queued`. Without this the
        # lead kept claiming a status describing a list it wasn't on.
        outreach.release_queued(db, day)
    return {**snapshot(db, day), "removed": cur.rowcount}


def overdue_days(due: str | None, day: str) -> int | None:
    """How many days past due, or None if it isn't (or has no date).

    One definition, used by the queue, the Leads table and the Replies inbox,
    because "10 Aug" rendered identically whether it was due tomorrow, due
    today or three days late is what made a permanently wedged follow-up look
    like a display that had simply stopped updating.
    """
    if not due:
        return None
    try:
        late = (dt.date.fromisoformat(day) - dt.date.fromisoformat(due[:10])).days
    except ValueError:
        return None
    return late if late > 0 else None


def snapshot(db: sqlite3.Connection, day: str | None = None) -> dict:
    """Today's list as it stands: every item, its lead, and its draft."""
    day = day or today()
    rows = db.execute(
        f"""SELECT q.position, q.reason, q.state, l.*, {_COLS},
                   d.body AS draft_body, d.touch AS draft_touch,
                   d.model AS draft_model, d.lang AS draft_lang,
                   d.created_at AS draft_at
              FROM queue_items q
              JOIN {LEADS_TABLE} l ON l.{FIELDS['place_id']} = q.place_id
              LEFT JOIN outreach o ON o.place_id = q.place_id
              LEFT JOIN drafts   d ON d.place_id = q.place_id
             WHERE q.day = ?
             ORDER BY q.position""", (day,)).fetchall()

    skips = outreach.skip_counts(db, [r["place_id"] for r in rows])

    items = []
    for row in rows:
        lead = to_lead(row)
        lead["outreach"] = to_outreach(row)
        attempts = lead["outreach"]["attempts"]
        due = row["next_followup_at"]
        items.append({
            "position": row["position"],
            "reason": row["reason"],
            "state": row["state"],
            "touch": min(attempts + 1, followups.max_touches()),
            # How late this follow-up is, in days, or None. Computed here so
            # the card and the rail cannot come to different answers, and so
            # "overdue" means the same thing everywhere it is shown.
            "overdue_days": overdue_days(due, day),
            "skips": skips.get(row["place_id"], 0),
            "lead": lead,
            "draft": ({"body": row["draft_body"], "touch": row["draft_touch"],
                       "model": row["draft_model"], "lang": row["draft_lang"],
                       "created_at": row["draft_at"]}
                      if row["draft_body"] else None),
        })

    return {"day": day, "items": items, "progress": progress(db, day),
            **cap_for(db)}


def draft_pending(db: sqlite3.Connection, limit: int = 5,
                  lang: str | None = None) -> dict:
    """Write drafts for the next few pending items that have none.

    Bounded rather than "do all 25" because each one is a network call: a
    request that takes a minute is a request something times out. The page
    calls this in a loop and shows the count going up.
    """
    day = today()
    rows = db.execute(
        """SELECT q.place_id FROM queue_items q
             LEFT JOIN drafts d ON d.place_id = q.place_id
            WHERE q.day = ? AND q.state = 'pending' AND d.place_id IS NULL
            ORDER BY q.position LIMIT ?""", (day, max(1, int(limit)))).fetchall()

    done, failed = [], []
    for row in rows:
        try:
            outreach.draft_for(db, row["place_id"], lang=lang)
            done.append(row["place_id"])
        except Exception as exc:      # noqa: BLE001 - one bad lead, not the batch
            failed.append({"place_id": row["place_id"], "error": str(exc)})

    remaining = db.execute(
        """SELECT COUNT(*) FROM queue_items q
             LEFT JOIN drafts d ON d.place_id = q.place_id
            WHERE q.day = ? AND q.state = 'pending' AND d.place_id IS NULL""",
        (day,)).fetchone()[0]

    return {"drafted": len(done), "failed": failed, "remaining": remaining}
