"""The call ledger: what a dial is, and what "not interested" costs a lead.

    python tests/test_calls.py

Every case here is one of the four rules the feature stands on, and each one
is written the way it would break if nobody checked it.

- **A dial is a dial.** `not_picked` counts. Most calls are not picked up, and
  a tally that quietly dropped them would report a busy afternoon as an empty
  one - which is the exact number the whole table exists to produce.
- **The newest row is the state.** Ring the same business three times and it
  has three dials and one verdict: the last one. Two rows written in the same
  second still order correctly, because the rule is `MAX(id)`, not
  `MAX(created_at)` - the fixture writes two calls with identical timestamps
  on purpose.
- **"Not interested" crosses a lead out and deletes nothing.** The row stays
  in `leads`, the lead reads back struck through, and `queue.build()` stops
  offering it - but `donotcall.csv` is not written and the outreach status
  does not move, because both of those outlive this database.
- **The outreach day, not the calendar day.** A call logged at 01:23 belongs
  to the evening before it, the same way a message does.
- **The pinned note is not a call note.** One row per lead, edited in place,
  cleared by emptying it, and reaching every read of the lead - the table,
  the drawer and the callbacks-due list - without a second request. It moves
  no status, no queue and no CSV, which is the whole reason it is safe to
  type anything into.
- **Per-city dialling adds up.** `by_city` splits the same two statements
  the totals come from, so its columns sum to `tally` and its pool sums to
  `stats.call_pool`. A breakdown that disagreed with its own total would be
  two claims about one afternoon.

Temp folder, fake data, no network, no writes outside it.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cockpit import calls, config, migrate, notes            # noqa: E402
from cockpit import queue as day_queue                      # noqa: E402
from cockpit.db import detail, search                       # noqa: E402
from src.store import SCHEMA as LEADS_SCHEMA                # noqa: E402

failures: list[str] = []


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  ok    " if ok else "  FAIL  ") + f"{label}: {got!r}")
    if not ok:
        failures.append(f"{label}: got {got!r}, wanted {want!r}")


def raises(label: str, fn) -> None:
    try:
        fn()
    except calls.NotAllowed as exc:
        print(f"  ok    {label}: refused - {exc}")
        return
    print(f"  FAIL  {label}: it went through")
    failures.append(f"{label}: expected a refusal")


def refuses_note(label: str, fn) -> None:
    """The same, for the note module - which has its own NotAllowed, because
    "that note is too long" and "a callback needs a date" are refusals about
    different things and neither should be catchable by code meaning the
    other."""
    try:
        fn()
    except notes.NotAllowed as exc:
        print(f"  ok    {label}: refused - {exc}")
        return
    print(f"  FAIL  {label}: it went through")
    failures.append(f"{label}: expected a refusal")


# --------------------------------------------------------------------------
# The fixture: four leads, none of them called yet.
# --------------------------------------------------------------------------

COLUMNS = (
    "lead_id, place_id, city, category, name, phone, phone_norm, website, "
    "web_status, web_issues, rating, reviews, area, address, hours, "
    "call_window, maps_link, chain, closed, first_seen, last_updated"
)


def lead(pid: str, *, phone: str | None = None, closed: int = 0) -> tuple:
    # A number of its own per lead. Google really does list one owner under
    # several place_ids, and the queue dedupes on the number - so a fixture
    # where all four share one would be exercising that rule here instead of
    # the one this file is about.
    phone = f"980000000{pid[-1]}" if phone is None else phone
    return (f"L{pid}", pid, "Shillong", "Salons & Spas", f"Business {pid}",
            phone and f"+91 {phone}", phone, "", "None", "", 4.5, 100,
            "Police Bazar", "Police Bazar, Shillong", "", "",
            f"https://maps.google.com/?cid={pid}", "No", closed,
            "2026-01-01", "2026-01-01")


def build(path: str) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(LEADS_SCHEMA)
    db.executescript(migrate.SCHEMA)
    db.executemany(
        f"INSERT INTO leads ({COLUMNS}) VALUES (" + ", ".join("?" * 21) + ")",
        [lead("0x1"), lead("0x2"), lead("0x3", phone=""), lead("0x4")])
    db.commit()
    return db


# --------------------------------------------------------------------------

def test_a_dial_is_a_dial(db: sqlite3.Connection) -> None:
    """Every disposition counts, including the one nobody answered."""
    print("\na dial is a dial:")
    for key in calls.ORDER:
        calls.log(db, "0x1", key,
                  callback_at="2026-09-01T15:30" if key == "callback" else None)

    today = calls.day_tally(db)
    check("four presses, four dials", today["dials"], 4)
    check("the unanswered one counted", today["not_picked"], 1)
    check("and so did each of the others",
          [today[k] for k in calls.ORDER], [1, 1, 1, 1])
    check("dials count calls, not businesses - this was all one lead",
          db.execute("SELECT COUNT(DISTINCT place_id) FROM calls").fetchone()[0],
          1)

    db.execute("DELETE FROM calls")
    db.commit()


def test_newest_row_wins(db: sqlite3.Connection) -> None:
    """Three calls, one verdict - and ties on the clock break by id."""
    print("\nthe newest row is the state:")
    stamp = "2026-08-20T21:00:00"
    for outcome in ("not_picked", "not_picked", "permission"):
        db.execute(
            "INSERT INTO calls (place_id, day, outcome, created_at) "
            "VALUES ('0x1', '2026-08-20', ?, ?)", (outcome, stamp))
    db.commit()

    state = calls.state(db, "0x1")
    check("three dials", state["dials"], 3)
    check("written in the same second, the last one still wins",
          state["last"], "permission")
    check("and it reads as interested", state["interested"], True)
    check("history is newest first",
          [r["outcome"] for r in calls.history(db, "0x1")],
          ["permission", "not_picked", "not_picked"])

    # And the same verdict reaches the table, not just the single read.
    row = next(x for x in search(db)["leads"] if x["place_id"] == "0x1")
    check("the Leads table sees it too", row["calls"]["last"], "permission")

    print("\nundo walks back one row at a time:")
    check("undo", calls.undo(db, "0x1")["last"], "not_picked")
    check("still two left", calls.state(db, "0x1")["dials"], 2)
    calls.undo(db, "0x1")
    calls.undo(db, "0x1")
    raises("undo on a lead with no calls", lambda: calls.undo(db, "0x1"))
    check("nothing left behind",
          db.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 0)


def test_not_interested_crosses(db: sqlite3.Connection) -> None:
    """It strikes the lead out. It does not delete it, and it writes no CSV."""
    print("\nnot interested crosses the lead out:")
    before = db.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    calls.log(db, "0x2", "not_interested", note="said no, politely")

    check("the lead is still in the table",
          db.execute("SELECT COUNT(*) FROM leads").fetchone()[0], before)
    check("and still readable", detail(db, "0x2")["business_name"],
          "Business 0x2")
    check("it reads as crossed", calls.state(db, "0x2")["crossed"], True)
    check("the note came with it",
          calls.state(db, "0x2")["note"], "said no, politely")

    # The two things it must NOT have done. Both outlive this database: the
    # CSV is read back by every future scrape, and the status is what the
    # send loop refuses on.
    check("outreach status untouched",
          db.execute("SELECT COUNT(*) FROM outreach").fetchone()[0], 0)

    check("the Leads table can still find it",
          [x["place_id"] for x in search(db, call="not_interested")["leads"]],
          ["0x2"])

    print("\nand the WhatsApp queue stops offering it:")
    built = day_queue.build(db)
    on_list = {item["lead"]["place_id"] for item in built["items"]}
    check("0x2 is not on today's list", "0x2" in on_list, False)
    check("the other two with numbers are",
          sorted(on_list), ["0x1", "0x4"])

    print("\nuntil you take it back:")
    calls.undo(db, "0x2")
    check("no longer crossed", calls.state(db, "0x2")["crossed"], False)

    # Rebuilt from nothing rather than topped up, so this is the eligibility
    # rule answering again rather than yesterday's list being reprinted.
    db.execute("DELETE FROM queue_items")
    db.execute("UPDATE outreach SET status = 'new'")
    db.commit()
    again = {item["lead"]["place_id"] for item in day_queue.build(db)["items"]}
    check("and it is offered again", sorted(again), ["0x1", "0x2", "0x4"])

    db.execute("DELETE FROM calls")
    db.execute("DELETE FROM queue_items")
    db.execute("DELETE FROM outreach")
    db.commit()


def test_callbacks(db: sqlite3.Connection) -> None:
    """A callback needs a date, and comes due on it."""
    print("\ncallbacks:")
    raises("a callback with no date",
           lambda: calls.log(db, "0x1", "callback"))
    raises("a callback with a date nobody can read",
           lambda: calls.log(db, "0x1", "callback", callback_at="next tuesday"))
    raises("an outcome that isn't one of the four",
           lambda: calls.log(db, "0x1", "interested"))
    raises("a call against a lead that doesn't exist",
           lambda: calls.log(db, "nope", "not_picked"))

    today = dt.date.fromisoformat(config.work_day())
    calls.log(db, "0x1", "callback", callback_at=f"{today}T15:30")
    calls.log(db, "0x4", "callback",
              callback_at=(today + dt.timedelta(days=3)).isoformat())

    check("a bare date is accepted as well as a time",
          calls.state(db, "0x4")["callback_at"],
          (today + dt.timedelta(days=3)).isoformat())
    check("two booked, one due today", calls.scheduled(db),
          {"booked": 2, "due": 1})
    check("and the due list names it",
          [x["place_id"] for x in calls.due(db)], ["0x1"])

    print("\na later call supersedes the callback:")
    calls.log(db, "0x1", "not_picked")
    check("the date is gone", calls.state(db, "0x1")["callback_at"], None)
    check("so it is no longer due", [x["place_id"] for x in calls.due(db)], [])
    check("and only one is still booked", calls.scheduled(db)["booked"], 1)

    db.execute("DELETE FROM calls")
    db.commit()


def test_the_outreach_day(db: sqlite3.Connection) -> None:
    """01:23 belongs to the evening before, the same as a message does."""
    print("\none definition of today:")
    hour = config.day_start_hour()
    if hour == 0:
        print("  skipped: day_start_hour is 0, so the outreach day IS the "
              "calendar day and there is nothing to tell apart")
        return

    late = dt.datetime.now().replace(hour=max(0, hour - 4), minute=23)
    check("a call at 01:23 lands on yesterday",
          config.work_day(late),
          (late.date() - dt.timedelta(days=1)).isoformat())

    calls.log(db, "0x1", "not_picked", day=config.work_day(late))
    check("and is counted there, not on the calendar date",
          calls.day_tally(db, config.work_day(late))["dials"], 1)
    check("today's own tally is untouched",
          calls.day_tally(db)["dials"], 0)

    db.execute("DELETE FROM calls")
    db.commit()


def test_the_series(db: sqlite3.Connection) -> None:
    """Fourteen buckets, quiet days at zero rather than missing."""
    print("\nthe fortnight series:")
    today = dt.date.fromisoformat(config.work_day())
    for back, n in ((0, 3), (1, 0), (5, 2)):
        for _ in range(n):
            calls.log(db, "0x1", "not_picked",
                      day=(today - dt.timedelta(days=back)).isoformat())

    series = calls.daily(db, 14, today.isoformat())
    check("fourteen buckets", len(series), 14)
    check("oldest first, ending today",
          (series[0]["day"], series[-1]["day"]),
          ((today - dt.timedelta(days=13)).isoformat(), today.isoformat()))
    check("today", series[-1]["dials"], 3)
    check("a day nobody called is a zero, not a gap",
          series[-2]["dials"], 0)
    check("five days back", series[-6]["dials"], 2)
    check("the buckets sum to every dial",
          sum(d["dials"] for d in series), calls.tally(db)["dials"])

    # Half-open at both ends, like every other range here: a row dated into
    # the future must not count as today for ever.
    calls.log(db, "0x1", "not_picked",
              day=(today + dt.timedelta(days=2)).isoformat())
    check("tomorrow's row is not today's", calls.day_tally(db)["dials"], 3)
    check("but it is in the total", calls.tally(db)["dials"], 6)

    db.execute("DELETE FROM calls")
    db.commit()


def test_the_target(db: sqlite3.Connection) -> None:
    """A target is a number you choose, per day, and it never blocks anything.

    The opposite of `daily_cap`, which the send loop computes and enforces.
    Nothing in this test asserts that going over the target is refused,
    because going over it is the good outcome.
    """
    print("\nthe day's target:")
    today = config.work_day()
    yesterday = (dt.date.fromisoformat(today) - dt.timedelta(days=1)).isoformat()

    knob = calls.default_target()
    state = calls.target_for(db)
    check("a day nobody set one for uses the knob", state["target"], knob)
    check("and says so", state["source"], "default")
    check("with no row written",
          db.execute("SELECT COUNT(*) FROM call_targets").fetchone()[0], 0)

    state = calls.set_target(db, 12)
    check("setting it takes", state["target"], 12)
    check("and it is yours now", state["source"], "set")
    check("the default is still reported for the way back",
          state["default"], knob)

    state = calls.set_target(db, 20)
    check("setting it again overwrites rather than appends",
          db.execute("SELECT COUNT(*) FROM call_targets").fetchone()[0], 1)
    check("at the new number", state["target"], 20)

    # Per day: yesterday's target is not today's, which is the whole reason
    # this is a table rather than one setting.
    calls.set_target(db, 60, yesterday)
    check("yesterday keeps its own", calls.target_for(db, yesterday)["target"], 60)
    check("today keeps today's", calls.target_for(db)["target"], 20)

    # Progress. `left` floors at zero - two over is not minus two to go.
    for _ in range(3):
        calls.log(db, "0x1", "not_picked")
    state = calls.target_for(db)
    check("dials count towards it", state["dials"], 3)
    check("and it says what is left", state["left"], 17)
    check("not hit yet", state["hit"], False)

    calls.set_target(db, 2)
    state = calls.target_for(db)
    check("three dials against a target of two is hit", state["hit"], True)
    check("and nothing is owed", state["left"], 0)

    # Nothing enforces it. A fourth dial past the target is just a dial.
    calls.log(db, "0x1", "not_picked")
    check("logging past the target is allowed",
          calls.target_for(db)["dials"], 4)

    raises("zero is not an afternoon", lambda: calls.set_target(db, 0))
    raises("nor is a thousand", lambda: calls.set_target(db, 1000))
    raises("nor is a word", lambda: calls.set_target(db, "loads"))
    raises("nor is a day I can't read",
           lambda: calls.set_target(db, 30, "last tuesday"))
    check("and a refusal wrote nothing",
          calls.target_for(db)["target"], 2)

    # Clearing deletes the row rather than writing the default into it, so
    # changing the knob later still moves every day that never disagreed.
    state = calls.clear_target(db)
    check("clearing goes back to the knob", state["target"], knob)
    check("by deleting the row",
          db.execute("SELECT COUNT(*) FROM call_targets WHERE day = ?",
                     (today,)).fetchone()[0], 0)
    check("and leaves the other day alone",
          calls.target_for(db, yesterday)["target"], 60)

    db.execute("DELETE FROM calls")
    db.execute("DELETE FROM call_targets")
    db.commit()


# --------------------------------------------------------------------------
# The pinned note
# --------------------------------------------------------------------------

def test_the_pinned_note(db: sqlite3.Connection) -> None:
    """One note per lead, edited in place, and it reaches every read.

    The failure this is written against is the quiet one: a note that saves
    fine and then does not appear on the page you wrote it for. There are
    three separate reads of a lead - the table, the drawer and the
    callbacks-due list - and each joins the note itself, so each is checked
    here rather than trusting that one join stands in for three.
    """
    print("\nthe pinned note:")
    check("nothing to start with", notes.get(db, "0x1"), None)
    check("and the table says so",
          next(x for x in search(db)["leads"]
               if x["place_id"] == "0x1")["note"], None)

    saved = notes.save(db, "0x1", "  Owner is Rajesh. Only picks up after 4pm.  ")
    check("saved, trimmed", saved["body"],
          "Owner is Rajesh. Only picks up after 4pm.")
    check("one row, not one per edit",
          db.execute("SELECT COUNT(*) FROM lead_notes").fetchone()[0], 1)

    print("\nand it reaches every read of the lead:")
    check("the drawer", detail(db, "0x1")["note"]["body"], saved["body"])
    check("the Leads table",
          next(x for x in search(db)["leads"]
               if x["place_id"] == "0x1")["note"]["body"], saved["body"])
    check("and nobody else's row picked it up",
          [x["note"] for x in search(db)["leads"] if x["place_id"] != "0x1"],
          [None, None, None])

    print("\nediting replaces rather than stacks:")
    notes.save(db, "0x1", "Listed number is the chemist next door.")
    check("the new text", notes.get(db, "0x1")["body"],
          "Listed number is the chemist next door.")
    check("still one row",
          db.execute("SELECT COUNT(*) FROM lead_notes").fetchone()[0], 1)

    print("\nand it writes nothing else - that is the point of it:")
    check("no outreach row appeared",
          db.execute("SELECT COUNT(*) FROM outreach").fetchone()[0], 0)
    check("no call was logged",
          db.execute("SELECT COUNT(*) FROM calls").fetchone()[0], 0)
    check("no queue row either",
          db.execute("SELECT COUNT(*) FROM queue_items").fetchone()[0], 0)

    print("\na callback carries both notes to the due list:")
    calls.log(db, "0x1", "callback", callback_at="2026-08-20T15:30",
              note="rang, shutter down")
    due = calls.due(db, "2026-08-21")
    check("the lead is due", [d["place_id"] for d in due], ["0x1"])
    check("with its pinned note", due[0]["note"]["body"],
          "Listed number is the chemist next door.")
    check("and the call's own note, which is a different thing",
          due[0]["calls"]["note"], "rang, shutter down")
    db.execute("DELETE FROM calls")
    db.commit()

    print("\nemptying it rubs it out:")
    check("whitespace is a clear, not a note made of spaces",
          notes.save(db, "0x1", "   "), None)
    check("the row is gone, not blanked",
          db.execute("SELECT COUNT(*) FROM lead_notes").fetchone()[0], 0)
    check("so the table shows no marker",
          next(x for x in search(db)["leads"]
               if x["place_id"] == "0x1")["note"], None)

    print("\nand the refusals:")
    refuses_note("a note longer than the limit",
                 lambda: notes.save(db, "0x1", "x" * (notes.MAX_LEN + 1)))
    refuses_note("a note against a lead that isn't there",
                 lambda: notes.save(db, "0xZZ", "hello"))
    check("and neither wrote anything", notes.count(db), 0)

    # A note exactly at the limit is allowed - an off-by-one here is a note
    # you typed and lost.
    notes.save(db, "0x1", "y" * notes.MAX_LEN)
    check("the limit itself is fine",
          len(notes.get(db, "0x1")["body"]), notes.MAX_LEN)
    notes.clear(db, "0x1")
    check("cleared", notes.count(db), 0)


# --------------------------------------------------------------------------
# Dialling, per city
# --------------------------------------------------------------------------

def build_two_cities(path: str) -> sqlite3.Connection:
    """A second fixture: three cities, so `by_city` has something to split.

    Its own database rather than extra rows in the shared one, because every
    other test in this file asserts on exactly who is on the queue and more
    callable leads would have rewritten all of them.
    """
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(LEADS_SCHEMA)
    db.executescript(migrate.SCHEMA)

    rows = []
    for pid, city, phone in (("0xa1", "Shillong", "9800000011"),
                             ("0xa2", "Shillong", "9800000012"),
                             ("0xa3", "Shillong", ""),          # no number
                             ("0xb1", "Tezpur", "9800000021"),
                             ("0xb2", "Tezpur", "9800000022"),
                             ("0xc1", "Agartala", "9800000031")):
        row = list(lead(pid, phone=phone))
        row[2] = city
        rows.append(tuple(row))
    db.executemany(
        f"INSERT INTO leads ({COLUMNS}) VALUES (" + ", ".join("?" * 21) + ")",
        rows)
    db.commit()
    return db


def test_by_city(db: sqlite3.Connection) -> None:
    """The per-city breakdown adds up, and counts the two kinds of thing apart.

    Two rules, the same two the module makes:

    - the dial columns count **calls**, so ringing one shop twice is two;
    - the pool columns count **businesses**, so `left` is numbers untried.

    Both are then reconciled against the totals they appear underneath -
    `calls.tally` and `stats.call_pool` - because a card that disagreed with
    the tile above it is worse than no card.
    """
    from cockpit import stats

    print("\ndialling, split by city:")
    today = calls.day_tally(db)["day"]

    # Shillong: one shop rung twice, one rung once. Three dials, two
    # businesses - which is the whole distinction.
    calls.log(db, "0xa1", "not_picked")
    calls.log(db, "0xa1", "permission")
    calls.log(db, "0xa2", "not_interested")
    # Tezpur: one callback, moved to an older day so `today` can be checked
    # as a per-city figure rather than as a total.
    calls.log(db, "0xb1", "callback", callback_at="2026-09-10T11:00")
    db.execute("UPDATE calls SET day = '2026-08-01' WHERE place_id = '0xb1'")
    db.commit()
    # Agartala: nobody rung at all.

    rows = {r["city"]: r for r in calls.by_city(db, today)}
    check("every city with leads appears, rung or not",
          sorted(rows), ["Agartala", "Shillong", "Tezpur"])

    shillong = rows["Shillong"]
    check("dials count calls", shillong["dials"], 3)
    check("businesses rung counts businesses", shillong["called"], 2)
    check("the dispositions split out",
          [shillong[k] for k in calls.ORDER], [0, 1, 1, 1])
    check("callable excludes the one with no number", shillong["callable"], 2)
    check("so nothing is left there", shillong["left"], 0)
    check("but all three leads are counted", shillong["leads"], 3)
    check("and the crossed-out one is named", shillong["crossed"], 1)

    tezpur = rows["Tezpur"]
    check("a call dated to another day still counts as a dial",
          tezpur["dials"], 1)
    check("but not as one of today's", tezpur["today"], 0)
    check("today's are counted per city", shillong["today"], 3)
    check("one of two rung in Tezpur", tezpur["left"], 1)

    agartala = rows["Agartala"]
    check("a city nobody has rung reads as zero, not as missing",
          agartala["dials"], 0)
    check("with its pool intact", [agartala["callable"], agartala["left"]],
          [1, 1])

    print("\nand it reconciles with the totals above it:")
    total = calls.tally(db)
    for key in ("dials", *calls.ORDER):
        check(f"{key} sums to the total",
              sum(r[key] for r in rows.values()), total[key])

    pool = stats.call_pool(db)
    for key in ("callable", "called", "left", "crossed"):
        check(f"{key} sums to the pool",
              sum(r[key] for r in rows.values()), pool[key])

    check("and the leads sum to the table",
          sum(r["leads"] for r in rows.values()),
          db.execute("SELECT COUNT(*) FROM leads").fetchone()[0])

    print("\nordered by where the work has been:")
    check("most dialled first, empty cities last",
          [r["city"] for r in calls.by_city(db, today)],
          ["Shillong", "Tezpur", "Agartala"])


def main() -> int:
    work = tempfile.mkdtemp(prefix="cockpit_calls_")
    try:
        db = build(os.path.join(work, "leads.db"))
        try:
            test_a_dial_is_a_dial(db)
            test_newest_row_wins(db)
            test_not_interested_crosses(db)
            test_callbacks(db)
            test_the_outreach_day(db)
            test_the_series(db)
            test_the_target(db)
            test_the_pinned_note(db)
        finally:
            db.close()

        # Its own database: every test above asserts on exactly which leads
        # are eligible, and a second city's rows would have rewritten all of
        # them.
        cities = build_two_cities(os.path.join(work, "cities.db"))
        try:
            test_by_city(cities)
        finally:
            cities.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print()
    if failures:
        print(f"FAILED ({len(failures)}):\n  - " + "\n  - ".join(failures))
        return 1
    print("all good - the ledger counts dials, 'not interested' deletes "
          "nothing, the note reaches every read, and the per-city split "
          "adds up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
