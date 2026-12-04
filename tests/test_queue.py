"""The send loop's clocks and guards, on a fixture built to break them.

    python tests/test_queue.py

`test_stats.py` proves the dashboard's arithmetic. This proves the things
that decide what you are shown tomorrow morning, and every case here is one
that actually happened in `data/leads.db`:

  the day boundary   a queue built at 23:07 and worked at 01:23 is one
                     sitting, not two days. 23 rows sat at `pending` for good
                     because the two halves looked under different dates.
  the stale exit     `next_followup_at <= today` has no floor, so a date once
                     past matches every morning for ever, and the cold sweep
                     could not reach the lead because it wanted the full touch
                     count. Two leads sat at the top of every queue from
                     7 August onward on exactly that.
  the cap's source   counted off `messages`, not off queue rows that may not
                     have flipped, and not restarting at midnight mid-session.
  one owner, one     Google lists one business under several place_ids. 20 of
  conversation       the first 499 leads share a number with another lead;
                     keyed on place_id alone that is three cold openers to one
                     owner on three different mornings.
  the earned ramp    weeks you sent in, not weeks since your first message.

Temp folder, fake data, no network, and nothing here touches data/leads.db.
"""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cockpit import config, migrate, outreach, queue as day_queue   # noqa: E402
from src.store import SCHEMA as LEADS_SCHEMA                        # noqa: E402

failures: list[str] = []


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  ok    " if ok else "  FAIL  ") + f"{label}: {got!r}")
    if not ok:
        failures.append(f"{label}: got {got!r}, wanted {want!r}")


def lead(pid: str, *, phone: str, web: str = "None", name: str | None = None) -> tuple:
    return (f"L{pid}", pid, "Shillong", "Salons & Spas", name or f"Business {pid}",
            phone and f"+91 {phone}", phone, "", web, "", 4.5, 100,
            "Police Bazar", "Police Bazar, Shillong", "", "",
            f"https://maps.google.com/?cid={pid}", "No", 0,
            "2026-01-01", "2026-01-01")


# Named explicitly, and deliberately not `store.FIELDS`: these five leads
# are frozen test data whose expected numbers are literals below, so the
# fixture has to keep meaning the same thing when a column is added to
# `leads`. An additive column arrives as NULL here, which is what a lead
# scraped before that column existed looks like anyway.
FIXTURE_COLUMNS = (
    "lead_id, place_id, city, category, name, phone, phone_norm, website, "
    "web_status, web_issues, rating, reviews, area, address, hours, "
    "call_window, maps_link, chain, closed, first_seen, last_updated"
)


def fixture(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(LEADS_SCHEMA)
    db.executescript(migrate.SCHEMA)
    db.executemany(
        f"INSERT INTO leads ({FIXTURE_COLUMNS}) VALUES ("
        + ", ".join("?" * 21) + ")",
        [
            lead("0x1", phone="9800000001"),
            lead("0x2", phone="9800000002"),
            # Two listings of one salon, sharing a landline. Exactly the shape
            # of the 20 duplicate numbers in the real database.
            lead("0x3", phone="9800000003", name="Glow Salon"),
            lead("0x4", phone="9800000003", name="Glow Salon & Spa"),
            lead("0x5", phone="9800000005"),
        ])
    db.commit()
    return db


# --------------------------------------------------------------------------

def test_work_day() -> None:
    """The outreach day rolls over at `day_start_hour`, not at midnight."""
    print("\nthe day boundary:")
    hour = config.day_start_hour()
    check("rolls over after midnight, not at it", hour > 0, True)

    evening = dt.datetime(2026, 8, 6, 23, 7)
    after = dt.datetime(2026, 8, 7, 1, 23)     # the real timestamp, to the minute
    check("a queue built at 23:07 is the 6th",
          config.work_day(evening), "2026-08-06")
    check("a send recorded at 01:23 is still the 6th",
          config.work_day(after), "2026-08-06")
    check("they are the same sitting",
          config.work_day(evening) == config.work_day(after), True)
    check("and 09:00 the next morning is not",
          config.work_day(dt.datetime(2026, 8, 7, 9, 0)), "2026-08-07")


def test_close_across_midnight(db: sqlite3.Connection) -> None:
    """A send after midnight closes the row on the list it belongs to."""
    print("\na send that lands on the previous day's list:")
    yesterday, today = "2026-08-06", "2026-08-07"
    db.execute(
        "INSERT INTO queue_items (day, place_id, position, reason, state) "
        "VALUES (?, '0x1', 1, 'new', 'pending')", (yesterday,))
    db.commit()

    outreach.record_sent(db, "0x1", "namaste", day=today)

    row = db.execute(
        "SELECT day, state FROM queue_items WHERE place_id = '0x1'").fetchone()
    check("the row it was on is the row that flipped", row["day"], yesterday)
    check("and it says sent", row["state"], "sent")
    check("nothing was left pending", db.execute(
        "SELECT COUNT(*) FROM queue_items WHERE state = 'pending'"
    ).fetchone()[0], 0)


def test_lapsed_exit(db: sqlite3.Connection) -> None:
    """A follow-up you never sent stops being offered every morning."""
    print("\nthe stale follow-up's exit:")
    grace = outreach._grace_days()
    stale = (dt.date.today() - dt.timedelta(days=grace + 1)).isoformat()
    fresh = (dt.date.today() - dt.timedelta(days=1)).isoformat()

    db.executemany(
        """INSERT INTO outreach (place_id, status, attempt_count,
                                 last_touch_at, next_followup_at)
           VALUES (?, 'sent', 1, ?, ?)""",
        [("0x2", f"{stale}T10:00:00", stale),
         ("0x5", f"{fresh}T10:00:00", fresh)])
    db.commit()

    swept = outreach.sweep_cold(db)
    check(f"one lapsed after {grace} days of grace", swept["lapsed"], 1)
    check("it took all three touches to go silent, so none did",
          swept["silent"], 0)

    def state_of(pid: str) -> tuple:
        r = db.execute("SELECT status, outcome, next_followup_at FROM outreach "
                       "WHERE place_id = ?", (pid,)).fetchone()
        return (r["status"], r["outcome"], r["next_followup_at"])

    check("the ignored one is cold, and says why",
          state_of("0x2"), ("cold", "lapsed", None))
    # This is the whole point: without a date, the follow-up predicate cannot
    # match it, so it stops being position 1 of every queue for ever.
    check("yesterday's is untouched - one day late is not written off",
          state_of("0x5")[0], "sent")


def test_one_owner_one_conversation(db: sqlite3.Connection) -> None:
    """Two listings of one business, one number, one message."""
    print("\none owner, one conversation:")
    day = config.work_day()
    built = day_queue.build(db, day)
    on_list = [i["lead"]["place_id"] for i in built["items"]]

    check("both duplicates were eligible",
          {"0x3", "0x4"} <= {r[0] for r in db.execute("SELECT place_id FROM leads")},
          True)
    check("but only one of them is on the list",
          len({"0x3", "0x4"} & set(on_list)), 1)

    phones = [i["lead"]["phone_digits"] for i in built["items"]]
    check("no number appears twice", len(phones), len(set(phones)))

    # And the hand-pick path refuses the other one by name, rather than
    # silently dropping it - you chose it deliberately.
    other = "0x4" if "0x3" in on_list else "0x3"
    result = day_queue.add_one(db, other, day)
    check("adding the twin by hand is refused", result["on_list"], False)
    check("and the refusal names the listing holding the number",
          "same number as" in (result["why"] or ""), True)


def test_cap_counts_messages(db: sqlite3.Connection) -> None:
    """The throttle reads what left, not what the plan said."""
    print("\nwhat the cap counts:")
    day = config.work_day()
    before = day_queue.sent_today(db, day)

    # A message recorded against no queue row at all - which is what a send
    # after midnight used to be, and what the correction path is now.
    db.execute(
        "INSERT INTO messages (place_id, direction, body, created_at) "
        "VALUES ('0x5', 'out', 'hello', ?)",
        (dt.datetime.now().isoformat(timespec="seconds"),))
    db.commit()

    check("a message with no queue row still spends the day's allowance",
          day_queue.sent_today(db, day), before + 1)
    check("and progress reports it apart from the queue's own count",
          day_queue.progress(db, day)["messages_sent"],
          day_queue.sent_today(db, day))


def test_correction_does_not_advance(db: sqlite3.Connection) -> None:
    """A correction is a second message, not message 2 of 3."""
    print("\na correction:")
    outreach.record_sent(db, "0x5", "first")
    first = outreach.state(db, "0x5")

    outreach.record_sent(db, "0x5", "sorry, typo", advance=False)
    after = outreach.state(db, "0x5")

    check("it is stored", db.execute(
        "SELECT COUNT(*) FROM messages WHERE place_id = '0x5' "
        "AND direction = 'out'").fetchone()[0], 2)
    check("but the touch count did not move",
          after["attempts"], first["attempts"])
    check("and neither did the follow-up date",
          after["next_followup_at"], first["next_followup_at"])


def test_earned_ramp(db: sqlite3.Connection) -> None:
    """Weeks you sent in, not weeks since your first message."""
    print("\nthe earned ramp:")
    db.execute("DELETE FROM messages")
    long_ago = dt.date.today() - dt.timedelta(weeks=9)
    db.execute(
        "INSERT INTO messages (place_id, direction, body, created_at) "
        "VALUES ('0x1', 'out', 'hello', ?)", (f"{long_ago}T10:00:00",))
    db.commit()

    info = day_queue.cap_for(db)
    check("one week was worked, nine weeks ago", info["weeks_worked"], 1)
    check("nothing since, so the ramp reset", info["rested"], True)
    check("no steps earned", info["weeks"], 0)
    check("the cap is the starting one, not the ceiling",
          info["cap"], info["base"])

    # Now work three separate weeks, ending this one.
    db.execute("DELETE FROM messages")
    for weeks in (2, 1, 0):
        stamp = dt.date.today() - dt.timedelta(weeks=weeks)
        db.execute(
            "INSERT INTO messages (place_id, direction, body, created_at) "
            "VALUES ('0x1', 'out', 'hello', ?)", (f"{stamp}T10:00:00",))
    db.commit()

    info = day_queue.cap_for(db)
    check("three weeks worked", info["weeks_worked"], 3)
    check("the ramp is running again", info["rested"], False)
    check("two steps earned - the first week is week zero", info["weeks"], 2)
    check("cap is base plus two steps",
          info["cap"], info["base"] + 2 * info["step"])


def test_expiry_and_queued(db: sqlite3.Connection) -> None:
    """An unworked day is closed out; `queued` describes an open list."""
    print("\nclosing out a day nobody worked:")
    stale = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    db.execute(
        "INSERT OR REPLACE INTO queue_items (day, place_id, position, reason, state)"
        " VALUES (?, '0x2', 1, 'new', 'pending')", (stale,))
    db.execute(
        "INSERT OR REPLACE INTO outreach (place_id, status, attempt_count) "
        "VALUES ('0x2', 'queued', 0)")
    db.commit()

    result = outreach.expire_stale_days(db, config.work_day())
    check("the abandoned row was closed out", result["expired"], 1)
    check("its state says so", db.execute(
        "SELECT state FROM queue_items WHERE day = ? AND place_id = '0x2'",
        (stale,)).fetchone()[0], "expired")
    check("and the lead is `new` again, not `queued` for a list that is gone",
          db.execute("SELECT status FROM outreach WHERE place_id = '0x2'"
                     ).fetchone()[0], "new")
    check("nothing that has been messaged was demoted", db.execute(
        "SELECT COUNT(*) FROM outreach WHERE status = 'new' AND attempt_count > 0"
    ).fetchone()[0], 0)


def test_overdue_days() -> None:
    """How late, in days - the thing a bare date could not say."""
    print("\noverdue, in days:")
    check("four days late", day_queue.overdue_days("2026-08-10", "2026-08-14"), 4)
    check("due today is not late", day_queue.overdue_days("2026-08-14", "2026-08-14"), None)
    check("due tomorrow is not late", day_queue.overdue_days("2026-08-15", "2026-08-14"), None)
    check("no date, no answer", day_queue.overdue_days(None, "2026-08-14"), None)
    check("a timestamp works too",
          day_queue.overdue_days("2026-08-10T10:00:00", "2026-08-14"), 4)


def main() -> int:
    work = tempfile.mkdtemp(prefix="cockpit_queue_")
    print(f"fixture: 5 leads, two of them one business under two listings\n"
          f"         {work}")

    test_work_day()
    test_overdue_days()

    # A fresh database per test that writes, so one test's rows are never
    # another's starting conditions - these are all statements about state.
    for i, fn in enumerate((
        test_close_across_midnight,
        test_lapsed_exit,
        test_one_owner_one_conversation,
        test_cap_counts_messages,
        test_correction_does_not_advance,
        test_earned_ramp,
        test_expiry_and_queued,
    )):
        db = fixture(os.path.join(work, f"leads{i}.db"))
        try:
            fn(db)
        finally:
            db.close()

    if failures:
        print(f"\nFAILED ({len(failures)}):")
        for line in failures:
            print(f"  - {line}")
        return 1

    print("\nall good - the clocks agree and nobody gets messaged twice")
    return 0


if __name__ == "__main__":
    sys.exit(main())
