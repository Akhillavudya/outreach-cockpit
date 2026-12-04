"""The only module that changes what a lead's outreach state is.

Status can move for four different reasons - you sent something, you skipped
for the day, a reply came back, an outcome was recorded. If each endpoint
wrote its own UPDATE they would disagree with each other inside a week, and
the disagreement would surface as a lead getting messaged after it asked you
to stop. So every transition in the plan's table happens here, in a
transaction, and the routers call functions.

What this writes to: `outreach`, `messages`, `drafts`, `queue_items`, and the
two CSVs. What it never writes to: `leads`, or anything else the lead
generator owns.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from . import followups
from .config import (CLIENTS_CSV, DONOTCALL_CSV, FIELDS, GEMINI_MODEL,
                     LEADS_TABLE, settings, work_day)
from .db import by_place_id
from .llm import generate_message, language as llm_language

# The lead generator's own CSV writer, imported rather than reimplemented:
# do-not-call has to be the same file, in the same format, that the next
# scrape reads back and filters on.
from src.store import GlobalList


class NotAllowed(Exception):
    """A transition that would be wrong to make. The message is for a person."""


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    """The outreach day, not the calendar date - see `config.work_day`. This
    is why a send at 01:23 still lands on the queue you built at 23:07."""
    return work_day()


# --------------------------------------------------------------------------
# Today's queue row, found across the days it might be on
#
# `queue_items` is keyed (day, place_id), and for a long time `record_sent`
# and `record_skipped` looked only under today's date while `record_reply`
# and `record_outcome` looked under every date. That asymmetry is what left
# 23 rows from one evening stuck at `pending` for good: the queue was built
# before midnight, the sends were recorded after it, and the two halves of
# one sitting never found each other.
#
# Both halves now go through this, so they cannot drift apart again.
# --------------------------------------------------------------------------

def _close_item(db: sqlite3.Connection, place_id: str, day: str,
                state: str) -> str | None:
    """Mark this lead's queue row `state`. Returns the day it was found on.

    Today's row first. Failing that, the newest still-open row on an earlier
    day - a list you built and walked away from is still the list this send
    belongs to. Rows already `sent` are never overwritten: those record
    something that happened.
    """
    cur = db.execute(
        "UPDATE queue_items SET state = ? "
        " WHERE day = ? AND place_id = ? AND state <> 'sent'",
        (state, day, place_id))
    if cur.rowcount:
        return day

    row = db.execute(
        "SELECT day FROM queue_items "
        " WHERE place_id = ? AND state = 'pending' AND day <= ? "
        " ORDER BY day DESC LIMIT 1", (place_id, day)).fetchone()
    if not row:
        return None
    db.execute("UPDATE queue_items SET state = ? WHERE day = ? AND place_id = ?",
               (state, row[0], place_id))
    return row[0]


# --------------------------------------------------------------------------
# Reading the current state
# --------------------------------------------------------------------------

DEFAULT_STATE = {
    "status": "new", "outcome": None, "attempts": 0,
    "last_touch_at": None, "next_followup_at": None, "blocked": False,
    "archived": False,
}

# Outcomes this module writes without going through `followups.OUTCOMES`,
# because nobody presses a button for them - the sweep does. Kept named here
# so a reader of `outreach.outcome` isn't left wondering where they came from.
SWEPT_OUTCOMES = ("no_reply", "lapsed")


def state(db: sqlite3.Connection, place_id: str) -> dict:
    """This lead's outreach row, or what a lead with no row means. Never
    None - the caller should not have to handle two shapes."""
    row = db.execute(
        """SELECT status, outcome, attempt_count, last_touch_at,
                  next_followup_at, block_flag, archived_at
             FROM outreach WHERE place_id = ?""", (place_id,)).fetchone()
    if not row:
        return dict(DEFAULT_STATE)
    return {
        "status": row["status"] or "new",
        "outcome": row["outcome"],
        "attempts": row["attempt_count"] or 0,
        "last_touch_at": row["last_touch_at"],
        "next_followup_at": row["next_followup_at"],
        "blocked": bool(row["block_flag"]),
        "archived": bool(row["archived_at"]),
    }


def history(db: sqlite3.Connection, place_id: str, direction: str = "out") -> list[str]:
    """What has already been said to this business, oldest first."""
    return [r[0] for r in db.execute(
        """SELECT body FROM messages WHERE place_id = ? AND direction = ?
            ORDER BY created_at, id""", (place_id, direction))]


def _ensure(db: sqlite3.Connection, place_id: str) -> None:
    db.execute(
        "INSERT OR IGNORE INTO outreach (place_id, status) VALUES (?, 'new')",
        (place_id,))


def _lead_row(db: sqlite3.Connection, place_id: str) -> sqlite3.Row:
    row = db.execute(
        f"SELECT * FROM {LEADS_TABLE} WHERE {FIELDS['place_id']} = ?",
        (place_id,)).fetchone()
    if not row:
        raise NotAllowed(f"No lead with place_id {place_id}")
    return row


# --------------------------------------------------------------------------
# Drafts
#
# Kept out of `messages` on purpose. `messages` is the record of what was
# actually sent; a draft you regenerated four times and never sent must not
# read back as four messages to that business.
# --------------------------------------------------------------------------

def read_draft(db: sqlite3.Connection, place_id: str) -> dict | None:
    row = db.execute(
        "SELECT body, touch, model, lang, created_at FROM drafts "
        "WHERE place_id = ?", (place_id,)).fetchone()
    return dict(row) if row else None


def write_draft(db: sqlite3.Connection, place_id: str, body: str, touch: int,
                model: str | None = None, lang: str | None = None) -> dict:
    db.execute(
        """INSERT INTO drafts (place_id, body, touch, model, lang, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(place_id) DO UPDATE SET
                body = excluded.body, touch = excluded.touch,
                model = excluded.model, lang = excluded.lang,
                created_at = excluded.created_at""",
        (place_id, body, touch, model, lang, _now()))
    db.commit()
    return {"body": body, "touch": touch, "model": model, "lang": lang,
            "created_at": _now()}


def draft_for(db: sqlite3.Connection, place_id: str, *,
              lang: str | None = None, regenerate: bool = True) -> dict:
    """Write this lead's next message and keep it.

    Calls Gemini, so it is slow (a second or two) and can raise LLMError. The
    stored draft is what the Send card shows; editing it in the box and
    pressing Sent stores what you actually sent, not this.

    `lang` is the language you picked in the UI, resolved to one of the three
    in `llm.LANGUAGES` here so the stored draft always records which one it
    is actually written in.
    """
    lead = by_place_id(db, place_id)
    if not lead:
        raise NotAllowed(f"No lead with place_id {place_id}")

    current = state(db, place_id)
    if current["status"] in followups.NEVER_SEND:
        raise NotAllowed(
            f"This lead is {current['status']} - drafting a message for it is "
            f"a mistake waiting to be sent.")

    chosen = llm_language(lang).key
    touch = min(current["attempts"] + 1, followups.max_touches())
    if not regenerate:
        # A kept draft has to match on language too - asking for Hindi and
        # being handed yesterday's Hinglish is the bug this whole option
        # exists to avoid.
        kept = read_draft(db, place_id)
        if kept and kept["touch"] == touch and kept.get("lang") == chosen:
            return kept

    body = generate_message(lead, touch=touch, lang=chosen,
                            previous=history(db, place_id, "out"))
    return write_draft(db, place_id, body, touch, GEMINI_MODEL, chosen)


# --------------------------------------------------------------------------
# Transitions
# --------------------------------------------------------------------------

def mark_queued(db: sqlite3.Connection, place_ids: list[str]) -> int:
    """Put fresh leads in the `queued` state. Only ever from `new` - a lead
    that has been sent to and is due a follow-up stays `sent`, because that is
    still the truest thing about it."""
    if not place_ids:
        return 0
    marks = ", ".join("?" * len(place_ids))
    db.execute(
        f"""INSERT INTO outreach (place_id, status, updated_at)
                 SELECT {FIELDS['place_id']}, 'queued', ?
                   FROM {LEADS_TABLE}
                  WHERE {FIELDS['place_id']} IN ({marks})
            ON CONFLICT(place_id) DO UPDATE SET
                 status = 'queued', updated_at = excluded.updated_at
                 WHERE outreach.status = 'new'""",
        (_now(), *place_ids))
    db.commit()
    return len(place_ids)


def record_sent(db: sqlite3.Connection, place_id: str, body: str, *,
                day: str | None = None, advance: bool = True) -> dict:
    """You pressed send in WhatsApp and then pressed Sent here.

    Nothing in this application sends anything. This records that you did,
    which is why it stores the body you actually had in the box rather than
    whatever the draft said before you edited it.

    `advance=False` records the message without moving the cadence: a
    correction sent a minute after the first one is a second row in
    `messages`, but it is not message 2 of 3 and must not consume a touch or
    push the follow-up date out by three days.
    """
    body = (body or "").strip()
    if not body:
        raise NotAllowed("Nothing to record - the message is empty.")

    current = state(db, place_id)
    if current["status"] in followups.NEVER_SEND:
        raise NotAllowed(
            f"This lead is marked {current['status']}. Sending to it again is "
            f"the one thing that list exists to prevent.")

    _lead_row(db, place_id)          # 404 rather than a dangling outreach row
    day = day or _today()

    if advance:
        touch = current["attempts"] + 1
    else:
        # A correction to a lead never messaged is still the first message.
        touch = max(1, current["attempts"])

    # A lead that has replied keeps `replied`: the conversation is the truest
    # thing about it, and its next date came from the outcome, not the cadence.
    conversing = current["status"] == "replied"
    status = current["status"] if conversing else "sent"
    # Keep the date that is already there when this is a conversation or a
    # correction; otherwise the cadence sets the next one. A correction to a
    # lead that somehow has no date still gets one - leaving it NULL would
    # quietly drop the lead out of the follow-up half of the queue.
    keep = conversing or (not advance and current["next_followup_at"])
    next_at = (current["next_followup_at"] if keep
               else followups.next_followup(touch))

    with db:                        # one transaction; all five writes or none
        _ensure(db, place_id)
        db.execute(
            """UPDATE outreach
                  SET status = ?, attempt_count = ?, last_touch_at = ?,
                      next_followup_at = ?, updated_at = ?
                WHERE place_id = ?""",
            (status, touch, _now(), next_at, _now(), place_id))
        db.execute(
            "INSERT INTO messages (place_id, direction, body, created_at) "
            "VALUES (?, 'out', ?, ?)", (place_id, body, _now()))
        db.execute("DELETE FROM drafts WHERE place_id = ?", (place_id,))
        _close_item(db, place_id, day, "sent")

    return {**state(db, place_id), "touch": touch}


def record_skipped(db: sqlite3.Connection, place_id: str, *,
                   day: str | None = None) -> dict:
    """Not today. Deliberately not a status change: a skip says something
    about your afternoon, not about the lead, and tomorrow's queue offers it
    again."""
    day = day or _today()
    with db:
        _close_item(db, place_id, day, "skipped")
    return state(db, place_id)


def skip_counts(db: sqlite3.Connection, place_ids: list[str]) -> dict[str, int]:
    """How many times each of these leads has been skipped, ever.

    A skip is a statement about your afternoon rather than about the lead,
    which is right - but skip the same business nine days running and that
    has stopped being about your afternoon. The Send card shows the count so
    the decision you keep making is one you can see yourself making.
    """
    if not place_ids:
        return {}
    marks = ", ".join("?" * len(place_ids))
    return {r[0]: r[1] for r in db.execute(
        f"""SELECT place_id, COUNT(*) FROM queue_items
             WHERE state = 'skipped' AND place_id IN ({marks})
             GROUP BY place_id""", place_ids)}


# --------------------------------------------------------------------------
# Closing out a day
#
# `queued` used to be written on the way into a queue and never written on
# the way out, so it drifted: 44 leads claimed it while 27 were on a list.
# A lead is `queued` because it is on an open list; the moment it isn't, it
# is `new` again and the funnel says something true.
# --------------------------------------------------------------------------

def release_queued(db: sqlite3.Connection, day: str | None = None) -> int:
    """Put back to `new` every untouched lead that is on no open list.

    Deliberately a sweep rather than a targeted update: `queued` is a
    statement about the queue, so the queue is what should decide it, and a
    rule applied to every row at once cannot leave one behind.
    """
    day = day or _today()
    cur = db.execute(
        """UPDATE outreach
              SET status = 'new', updated_at = ?
            WHERE status = 'queued'
              AND COALESCE(attempt_count, 0) = 0
              AND place_id NOT IN (SELECT place_id FROM queue_items
                                    WHERE day >= ? AND state = 'pending')""",
        (_now(), day))
    return cur.rowcount


def expire_stale_days(db: sqlite3.Connection, day: str | None = None) -> dict:
    """Close out pending rows left on days before `day`.

    An unworked day is not carried forward - its leads are, because they go
    back to `new` and the next build picks them up on merit. What is not
    carried forward is the row, which would otherwise sit at `pending` for
    good: six days of them had already built up before this existed.
    """
    day = day or _today()
    with db:
        cur = db.execute(
            "UPDATE queue_items SET state = 'expired' "
            " WHERE day < ? AND state = 'pending'", (day,))
        expired = cur.rowcount
        released = release_queued(db, day)
    return {"expired": expired, "released": released}


def record_reply(db: sqlite3.Connection, place_id: str, text: str, *,
                 label: str | None = None, note: str = "") -> dict:
    """They wrote back, and you pasted it in.

    Two things happen and they are separable on purpose. Storing the reply is
    a record of what happened, so it always happens: the message goes into
    `messages` as an inbound row and the cadence stops, because a business
    that answered must never receive "message 2 of 3" three days later.
    Applying an outcome is a *decision* - it can end a lead permanently and
    write a CSV - so it happens only when a label was passed. The classifier
    proposes; this function is never the thing that guesses.

    `won` and `dnc` don't move: a reply arriving after you closed a lead out
    is still worth keeping, but it is not a reason to reopen it.
    """
    body = (text or "").strip()
    if not body:
        raise NotAllowed("Nothing to record - the reply is empty.")

    rule = None
    if label:
        rule = followups.outcome(label)
        if not rule:
            raise NotAllowed(
                f"Unknown reply label '{label}'. One of: "
                f"{', '.join(followups.OUTCOMES)}")

    _lead_row(db, place_id)          # 404 rather than a dangling outreach row
    before = state(db, place_id)

    # An outcome rewrites status, and on a lead you already closed out that
    # would quietly reopen it. Refused before anything is written, so the
    # same paste succeeds with no label and the reply is still kept.
    if rule and before["status"] in followups.NEVER_SEND:
        raise NotAllowed(
            f"This lead is already {before['status']}. Log the reply without a "
            f"label - changing that verdict should be a deliberate act, not a "
            f"side effect of pasting a message.")

    with db:                        # the record of the reply, in one go
        _ensure(db, place_id)
        db.execute(
            """INSERT INTO messages (place_id, direction, body, classified,
                                     created_at)
                    VALUES (?, 'in', ?, ?, ?)""",
            (place_id, body, label, _now()))
        db.execute(
            """UPDATE outreach
                  SET status = CASE WHEN status IN ('won', 'dnc')
                                    THEN status ELSE 'replied' END,
                      next_followup_at = NULL,
                      updated_at = ?
                WHERE place_id = ?""",
            (_now(), place_id))
        # The draft waiting for this lead is the next cold touch, written
        # before they answered. Sending it now would read as not having
        # listened, so it goes; the Send card writes a fresh one on demand.
        db.execute("DELETE FROM drafts WHERE place_id = ?", (place_id,))
        # And it comes off today's list for the same reason - the queue
        # offers cold outreach, and this is a conversation now.
        db.execute(
            "UPDATE queue_items SET state = 'skipped' "
            "WHERE place_id = ? AND state = 'pending'", (place_id,))

    applied = None
    if rule:
        applied = record_outcome(db, place_id, rule.key, note=note)

    return {
        **state(db, place_id),
        "label": label,
        "was": before["status"],
        "outcome_applied": rule.key if rule else None,
        "csv": (applied or {}).get("csv"),
    }


def record_outcome(db: sqlite3.Connection, place_id: str, key: str, *,
                   note: str = "") -> dict:
    """What came of it. Three of the six end the lead permanently and write a
    CSV that the next scrape reads back, so this is the one transition that
    reaches outside the database."""
    rule = followups.outcome(key)
    if not rule:
        raise NotAllowed(
            f"Unknown outcome '{key}'. One of: {', '.join(followups.OUTCOMES)}")

    row = _lead_row(db, place_id)
    next_at = (dt.date.today() + dt.timedelta(days=rule.days)).isoformat() \
        if rule.days else None

    with db:
        _ensure(db, place_id)
        db.execute(
            """UPDATE outreach
                  SET status = ?, outcome = ?, next_followup_at = ?,
                      block_flag = MAX(COALESCE(block_flag, 0), ?),
                      updated_at = ?
                WHERE place_id = ?""",
            (rule.status, rule.key, next_at, 1 if rule.block else 0,
             _now(), place_id))
        # A final outcome takes the lead off the rest of today's list too;
        # leaving it pending would offer you a business you just closed out.
        if rule.status in followups.FINISHED:
            db.execute(
                "UPDATE queue_items SET state = 'skipped' "
                "WHERE place_id = ? AND state = 'pending'", (place_id,))
            db.execute("DELETE FROM drafts WHERE place_id = ?", (place_id,))

    written = _write_csv(rule.csv, row, note or rule.note) if rule.csv else None
    return {**state(db, place_id), "csv": written}


def _write_csv(csv: str, row: sqlite3.Row, note: str) -> dict:
    """Append to donotcall.csv or clients.csv, through the lead generator's
    own writer so the file stays the format the next scrape filters on."""
    path = DONOTCALL_CSV if csv == "donotcall" else CLIENTS_CSV
    lead = {
        "lead_id": row[FIELDS["lead_id"]],
        "name": row[FIELDS["business_name"]],
        "phone": row[FIELDS["phone_display"]],
        "city": row[FIELDS["city"]],
    }
    listing = GlobalList(path)
    added = listing.add(lead, note.strip())
    if added:
        listing.save()
    return {"file": csv, "path": path, "added": added}


# --------------------------------------------------------------------------
# Visibility: archive and delete
#
# Neither of these is a real DELETE. `leads` is the scraper's table - the
# cockpit is not allowed to write to it, let alone drop a row from it - so
# "removed from the app" has to mean something else here. Both are additive
# writes to `outreach` plus, for delete, the same donotcall.csv path the
# reply outcomes already use.
# --------------------------------------------------------------------------

def set_archived(db: sqlite3.Connection, place_id: str, archived: bool) -> dict:
    """Hide a lead from the default Leads view, or bring it back.

    Purely cockpit-side bookkeeping - it touches nothing outreach status
    cares about and writes no CSV, so it is fully reversible either way.
    Also pulled off today's queue while archived: "set aside for later" and
    "on today's list" shouldn't be true at once.
    """
    _lead_row(db, place_id)
    with db:
        _ensure(db, place_id)
        db.execute(
            "UPDATE outreach SET archived_at = ?, updated_at = ? WHERE place_id = ?",
            (_now() if archived else None, _now(), place_id))
        if archived:
            db.execute(
                "UPDATE queue_items SET state = 'skipped' "
                "WHERE place_id = ? AND state = 'pending'", (place_id,))
    return state(db, place_id)


def delete_lead(db: sqlite3.Connection, place_id: str, *, note: str = "") -> dict:
    """The operator decided this business isn't worth pursuing at all.

    Not a row deletion - it can't be, `leads` is off limits. Instead this is
    the permanent version of archive: status moves to `dnc` (so nothing here
    or in the Send queue can message it again), it's appended to
    donotcall.csv (so the next scrape doesn't bring it back either), and it's
    archived (so it drops out of the table). Refused on a lead already won -
    a client isn't something a stray click should be able to block.
    """
    row = _lead_row(db, place_id)
    current = state(db, place_id)
    if current["status"] == "won":
        raise NotAllowed("This lead is a client - it can't be deleted.")

    with db:
        _ensure(db, place_id)
        db.execute(
            """UPDATE outreach
                  SET status = 'dnc', outcome = 'removed', archived_at = ?,
                      updated_at = ?
                WHERE place_id = ?""",
            (_now(), _now(), place_id))
        db.execute("DELETE FROM drafts WHERE place_id = ?", (place_id,))
        db.execute(
            "UPDATE queue_items SET state = 'skipped' "
            "WHERE place_id = ? AND state = 'pending'", (place_id,))

    written = _write_csv("donotcall", row, note or "removed from the cockpit")
    return {**state(db, place_id), "csv": written}


def _grace_days() -> int:
    """How long an overdue follow-up waits before the lead is written off."""
    try:
        days = int(settings().get("followup_grace", 7))
    except (TypeError, ValueError):
        return 7
    return max(1, days)


def sweep_cold(db: sqlite3.Connection) -> dict:
    """Leads the sequence is finished with, in the two ways that can happen.

    **Silent** - took all three touches and never answered. This is the one
    the cadence was designed around.

    **Lapsed** - a follow-up came due and you never sent it. For a long time
    there was no exit for this at all: the follow-up predicate is
    `next_followup_at <= today`, so a date once past matches every day
    forever, and the silent sweep could not reach the lead because it
    requires the full touch count. Two leads sat at the top of every queue
    from 7 August onward on exactly that. A follow-up you have ignored for a
    week is a follow-up you are not going to send, and the queue should say
    so rather than offering it to you every morning for the rest of the year.

    Run at the top of every queue build and once at startup, rather than on a
    timer: a status that only changes when something asks for it is a status
    you can explain.
    """
    today = dt.date.today()
    silent_cutoff = (today - dt.timedelta(
        days=followups.cold_after_days())).isoformat()
    lapsed_cutoff = (today - dt.timedelta(days=_grace_days())).isoformat()

    with db:
        silent = db.execute(
            """UPDATE outreach
                  SET status = 'cold', outcome = COALESCE(outcome, 'no_reply'),
                      updated_at = ?
                WHERE status = 'sent'
                  AND attempt_count >= ?
                  AND next_followup_at IS NULL
                  AND date(last_touch_at) <= date(?)""",
            (_now(), followups.max_touches(), silent_cutoff)).rowcount

        lapsed = db.execute(
            """UPDATE outreach
                  SET status = 'cold', outcome = COALESCE(outcome, 'lapsed'),
                      next_followup_at = NULL, updated_at = ?
                WHERE status = 'sent'
                  AND next_followup_at IS NOT NULL
                  AND date(next_followup_at) <= date(?)""",
            (_now(), lapsed_cutoff)).rowcount

        if lapsed or silent:
            # Nothing cold belongs on an open list.
            db.execute(
                """UPDATE queue_items SET state = 'expired'
                    WHERE state = 'pending'
                      AND place_id IN (SELECT place_id FROM outreach
                                        WHERE status = 'cold')""")

    return {"silent": silent, "lapsed": lapsed}


def sweep(db: sqlite3.Connection, day: str | None = None) -> dict:
    """Every ageing rule, in one call.

    Called from the queue build and from app startup. Startup matters: before
    it, nothing aged unless you happened to open the Send page, so a week
    away left the pipeline looking exactly as you left it.
    """
    day = day or _today()
    return {**sweep_cold(db), **expire_stale_days(db, day)}
