"""Phase F's acceptance test: every dashboard number reconciles.

    python tests/test_stats.py

Two passes, and they check different things.

**A fixture with the answers written out by hand.** Seven leads, four outreach
rows, seven messages across three weeks, five dials across two days, four
queue items - small enough that every expected number below is a literal
somebody counted on paper, not a value produced by the code under test.

**A reconciliation.** Every number `stats.overview()` returns is recomputed
with a second statement, written separately and deliberately differently -
correlated subqueries where the module uses a LEFT JOIN and a GROUP BY, date
ranges where it uses SQLite's week arithmetic. Then the two are compared. That
pass runs against the fixture *and*, if it exists, against the real
`data/leads.db` - read-only, SELECTs only, so it can be run any time.

No network, no server, no writes outside a temp folder.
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

from cockpit import (calls as call_log, config, migrate,      # noqa: E402
                     queue as day_queue, stats)
from cockpit.db import connect                              # noqa: E402
from src.store import SCHEMA as LEADS_SCHEMA                # noqa: E402

REAL_DB = os.path.join(ROOT, "data", "leads.db")

# The labels the dashboard treats as a good week, written out here rather than
# imported: a test that imports the constant it is checking checks nothing.
POSITIVE = ("positive", "won")
WEAK = ("None", "Social Only", "Free Builder", "Dead Site")

failures: list[str] = []


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  ok    " if ok else "  FAIL  ") + f"{label}: {got!r}")
    if not ok:
        failures.append(f"{label}: got {got!r}, wanted {want!r}")


# --------------------------------------------------------------------------
# The fixture
# --------------------------------------------------------------------------

def lead(pid: str, city: str, web: str, *, phone: str = "9800000000",
         closed: int = 0) -> tuple:
    return (f"L{pid}", pid, city, "Salons & Spas", f"Business {pid}",
            phone and f"+91 {phone}", phone, "", web, "", 4.5, 100,
            "Police Bazar", f"Police Bazar, {city}", "", "",
            f"https://maps.google.com/?cid={pid}", "No", closed,
            "2026-01-01", "2026-01-01")


# Named explicitly, and deliberately not `store.FIELDS`: these seven leads
# are frozen test data whose expected numbers are literals below, so the
# fixture has to keep meaning the same thing when a column is added to
# `leads`. An additive column arrives as NULL here, which is what a lead
# scraped before that column existed looks like anyway.
FIXTURE_COLUMNS = (
    "lead_id, place_id, city, category, name, phone, phone_norm, website, "
    "web_status, web_issues, rating, reviews, area, address, hours, "
    "call_window, maps_link, chain, closed, first_seen, last_updated"
)


def build_fixture(path: str, monday: dt.date) -> sqlite3.Connection:
    """Seven leads, four outreach rows, seven messages, four queue items.

    Dated relative to `monday` so the week tiles are exercised whatever day
    the test is run on: three messages this week, two last week, and one nine
    weeks back that an eight-week series has to leave out.
    """
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(LEADS_SCHEMA)
    db.executescript(migrate.SCHEMA)

    db.executemany(
        f"INSERT INTO leads ({FIXTURE_COLUMNS}) VALUES ("
        + ", ".join("?" * 21) + ")",
        [
            lead("0x1", "Shillong", "None"),                      # prospect
            lead("0x2", "Shillong", "Real Site"),
            lead("0x3", "Shillong", "None", phone=""),            # no phone
            lead("0x4", "Guwahati", "Social Only"),
            lead("0x5", "Guwahati", "Dead Site", closed=1),       # closed
            lead("0x6", "Guwahati", "Free Builder"),
            lead("0x7", "Tezpur", "Real Site"),
        ])

    # place_id, status, outcome, attempts, last_touch, next_followup, block,
    # archived
    db.executemany(
        """INSERT INTO outreach (place_id, status, outcome, attempt_count,
                                 last_touch_at, next_followup_at, block_flag,
                                 archived_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            ("0x1", "sent",    None,       2, f"{monday}T10:00:00",
             (monday + dt.timedelta(days=3)).isoformat(), 0, None),
            ("0x2", "replied", "positive", 1, f"{monday}T10:05:00", None, 0, None),
            ("0x3", "queued",  None,       0, None, None, 0, None),
            ("0x4", "dnc",     "negative", 1,
             f"{monday - dt.timedelta(days=7)}T10:00:00", None, 0, None),
            ("0x5", "won",     "won",      3,
             f"{monday - dt.timedelta(days=7)}T11:00:00", None, 0, None),
            # Archived, never touched - it must still count as `new`.
            ("0x6", "new",     None,       0, None, None, 0, f"{monday}T09:00:00"),
            # 0x7 gets no row at all, which is also `new`.
        ])

    def at(days: int, hh: int) -> str:
        return f"{monday + dt.timedelta(days=days)}T{hh:02d}:00:00"

    db.executemany(
        "INSERT INTO messages (place_id, direction, body, classified, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            ("0x1", "out", "touch 1", None, at(0, 10)),
            ("0x1", "out", "touch 2", None, at(1, 10)),
            ("0x2", "out", "touch 1", None, at(0, 11)),
            ("0x2", "in",  "haan bhejo details", "positive", at(1, 12)),
            ("0x4", "in",  "no thanks", "negative", at(2, 12)),
            ("0x4", "out", "touch 1", None, at(-7, 10)),
            ("0x5", "out", "touch 1", None, at(-63, 10)),   # nine weeks back
        ])

    # Five dials across two outreach days, against four businesses. Three of
    # them are today, so the headline row of the dashboard has something in
    # it whatever day the test is run on; the other two are a week back, so
    # "this week" and "all of it" are different numbers and a query that
    # forgot its lower bound would show up.
    today = config.work_day()
    week_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat()
    db.executemany(
        "INSERT INTO calls (place_id, day, outcome, callback_at, note, "
        "created_at) VALUES (?, ?, ?, ?, NULL, ?)",
        [
            # Rung twice: not picked first, then they answered and said yes.
            ("0x1", today, "not_picked", None, f"{today}T11:00:00"),
            ("0x1", today, "permission", None, f"{today}T16:30:00"),
            # A callback booked for tomorrow: scheduled, but not yet due.
            ("0x2", today, "callback",
             (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat(),
             f"{today}T16:40:00"),
            ("0x4", week_ago, "not_interested", None, f"{week_ago}T10:00:00"),
            ("0x6", week_ago, "not_picked", None, f"{week_ago}T10:05:00"),
        ])

    # Today aims at 25 dials because somebody typed 25. The week-ago day has
    # no row at all, which is the common case and must fall back to the knob.
    db.execute("INSERT INTO call_targets (day, target, updated_at) "
               "VALUES (?, 25, ?)", (today, f"{today}T09:00:00"))

    db.executemany(
        "INSERT INTO queue_items (day, place_id, position, reason, state) "
        "VALUES (?, ?, ?, 'new', ?)",
        [(dt.date.today().isoformat(), pid, i + 1, st) for i, (pid, st) in
         enumerate([("0x1", "sent"), ("0x2", "sent"), ("0x3", "skipped"),
                    ("0x4", "pending")])])

    db.commit()
    return db


def test_fixture(db: sqlite3.Connection, monday: dt.date) -> None:
    """The numbers, against seven leads somebody counted by hand."""
    out = stats.overview(db)

    print("\nthe pool:")
    t = out["totals"]
    check("leads", t["leads"], 7)
    check("contactable (phone, not closed)", t["contactable"], 5)
    check("prospects (weak web presence)", t["prospects"], 5)
    check("archived", t["archived"], 1)
    check("messaged at least once", t["messaged"], 4)
    check("businesses that wrote back", t["replied"], 2)

    print("\nthe pipeline:")
    pipe = {row["status"]: row["leads"] for row in out["pipeline"]}
    check("new (one 'new' row, one with no row at all)", pipe["new"], 2)
    check("queued", pipe["queued"], 1)
    check("sent", pipe["sent"], 1)
    check("replied", pipe["replied"], 1)
    check("won", pipe["won"], 1)
    check("cold", pipe["cold"], 0)
    check("dnc", pipe["dnc"], 1)
    check("pipeline sums to every lead", sum(pipe.values()), 7)

    print("\nby city:")
    cities = {c["city"]: c for c in out["cities"]}
    check("order is biggest first, then alphabetical",
          [c["city"] for c in out["cities"]], ["Guwahati", "Shillong", "Tezpur"])
    check("Shillong: leads", cities["Shillong"]["leads"], 3)
    check("Shillong: prospects", cities["Shillong"]["prospects"], 2)
    check("Shillong: contactable", cities["Shillong"]["contactable"], 2)
    check("Shillong: messaged", cities["Shillong"]["messaged"], 2)
    check("Shillong: replied", cities["Shillong"]["replied"], 1)
    check("Guwahati: messaged", cities["Guwahati"]["messaged"], 2)
    check("Guwahati: won", cities["Guwahati"]["won"], 1)
    check("Tezpur: nothing worked yet", cities["Tezpur"]["messaged"], 0)

    print("\nthe phone:")
    c = out["calls"]
    check("dials today - two to one business, one to another",
          c["today"]["dials"], 3)
    check("today's not picked", c["today"]["not_picked"], 1)
    check("today's whatsapp yes", c["today"]["permission"], 1)
    check("today's callbacks", c["today"]["callback"], 1)
    check("nobody said no today", c["today"]["not_interested"], 0)
    check("this week is the same three - the other two were last week",
          c["week"]["dials"], 3)
    check("all five dials, ever", c["total"]["dials"], 5)
    check("a dial counts the call, not the business: 0x1 was rung twice",
          c["total"]["not_picked"], 2)
    check("one callback booked, none due yet", c["callbacks"],
          {"booked": 1, "due": 0})
    check("fourteen daily buckets", len(c["daily"]), 14)
    check("the newest bucket is today, and holds today's three",
          (c["daily"][-1]["day"], c["daily"][-1]["dials"]), (out["day"], 3))
    check("the buckets sum to every dial inside the fortnight",
          sum(d["dials"] for d in c["daily"]), 5)
    check("four of the five callable businesses have been rung",
          {k: c["pool"][k] for k in ("callable", "called", "left")},
          {"callable": 5, "called": 4, "left": 1})
    check("one is crossed out - and it is still one of the seven leads",
          c["pool"]["crossed"], 1)
    # A target, not a cap. Three dials against the 25 somebody typed.
    check("today aims at the target that was typed", c["target"]["target"], 25)
    check("and knows it was typed", c["target"]["source"], "set")
    check("three of twenty-five done", c["target"]["dials"], 3)
    check("twenty-two to go", c["target"]["left"], 22)
    check("not hit", c["target"]["hit"], False)

    print("\nthis week:")
    week = out["week"]
    check("week starts on Monday", week["start"], monday.isoformat())
    check("messages sent", week["sent"], 3)
    check("businesses messaged (0x1 got two touches, counts once)",
          week["businesses"], 2)
    check("businesses that replied", week["replied"], 2)
    check("positive replies, per business", week["positive"], 1)

    print("\neight weeks:")
    series = out["weekly"]
    check("eight buckets", len(series), 8)
    check("oldest bucket is seven weeks back",
          series[0]["week"], (monday - dt.timedelta(weeks=7)).isoformat())
    check("last week", {k: series[-2][k] for k in ("sent", "businesses")},
          {"sent": 1, "businesses": 1})
    check("this week", {k: series[-1][k] for k in ("sent", "replied", "positive")},
          {"sent": 3, "replied": 2, "positive": 1})
    check("the nine-week-old send is outside the window",
          sum(w["sent"] for w in series), 4)

    print("\ntoday, and the cap:")
    # The fixture's three in-week sends sit on monday and monday+1, so on a
    # Monday or a Tuesday one of them IS today. Computed from those offsets
    # rather than pinned to zero, which was only true Wednesday to Sunday and
    # turned this check red on the other two days for reasons that had
    # nothing to do with the code under it.
    sent_today = sum(1 for off in (0, 1, 0)
                     if (monday + dt.timedelta(days=off)).isoformat()
                     == out["day"])
    check("today's queue", out["today"],
          {"planned": 4, "sent": 2, "skipped": 1, "pending": 1, "expired": 0,
           # The number the cap is actually enforced against. Counted off
           # `messages`, not off `queue_items` - which is the point: two
           # queue rows say `sent`, and whether either is a message that left
           # today is a separate question with a separate answer.
           "messages_sent": sent_today})
    health = out["cap"]["health"]
    check("health counts businesses, not messages", health["sends"], 4)
    check("one of them said no", health["bad"], 1)
    check("rate", round(health["rate"], 4), 0.25)
    check("four sends is not enough to judge",
          health["sends"] < health["min_sends"], True)
    check("so the ramp is not held", health["held"], False)

    # The ramp counts weeks you *sent in*, not weeks since the first message.
    # The fixture's sends fall in three distinct weeks - nine weeks back, last
    # week, and this one - so two steps have been earned, not nine. The old
    # arithmetic handed out nine steps for a gap in which nothing happened,
    # which is exactly the pattern the ramp exists to prevent.
    check("three weeks were worked", out["cap"]["weeks_worked"], 3)
    check("so two steps are earned, not nine", out["cap"]["weeks"], 2)
    check("and the gap didn't reset it, because you sent this week",
          out["cap"]["rested"], False)
    check("cap = base + 2 steps",
          out["cap"]["cap"],
          out["cap"]["base"] + 2 * out["cap"]["step"])


# --------------------------------------------------------------------------
# The reconciliation
#
# Every query below is written out longhand and deliberately not the way
# stats.py writes it. Where the module LEFT JOINs and GROUP BYs, this
# correlates a subquery; where it asks SQLite for the Monday of a row's week,
# this compares against a date range worked out in Python. Two routes to the
# same number is the only way to catch a wrong one.
# --------------------------------------------------------------------------

def one(db: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    return db.execute(sql, params).fetchone()[0] or 0


def reconcile(db: sqlite3.Connection, where: str) -> None:
    out = stats.overview(db)
    t, weak = out["totals"], WEAK

    print(f"\nreconciling {where}:")
    check("leads", t["leads"], one(db, "SELECT COUNT(*) FROM leads"))
    check("contactable", t["contactable"], one(
        db, "SELECT COUNT(*) FROM leads "
            "WHERE COALESCE(phone_norm, '') <> '' AND COALESCE(closed, 0) = 0"))
    check("prospects", t["prospects"], one(
        db, "SELECT COUNT(*) FROM leads WHERE web_status IN (?, ?, ?, ?)", weak))
    # `IN (SELECT ...)` rather than a join, and scoped to leads that exist -
    # an outreach row pointing at a place_id no scrape ever produced is not a
    # lead, and must not be counted as one.
    check("archived", t["archived"], one(
        db, "SELECT COUNT(*) FROM outreach WHERE archived_at IS NOT NULL "
            "AND place_id IN (SELECT place_id FROM leads)"))
    check("messaged", t["messaged"], one(
        db, "SELECT COUNT(*) FROM outreach WHERE attempt_count > 0 "
            "AND place_id IN (SELECT place_id FROM leads)"))
    check("replied", t["replied"], one(
        db, "SELECT COUNT(DISTINCT place_id) FROM messages "
            "WHERE direction = 'in' AND place_id IN (SELECT place_id FROM leads)"))

    for row in out["pipeline"]:
        check(f"pipeline: {row['status']}", row["leads"], one(
            db, "SELECT COUNT(*) FROM leads l WHERE COALESCE("
                "(SELECT status FROM outreach o WHERE o.place_id = l.place_id),"
                " 'new') = ?", (row["status"],)))
    check("pipeline sums to leads",
          sum(r["leads"] for r in out["pipeline"]),
          one(db, "SELECT COUNT(*) FROM leads"))

    for city in out["cities"]:
        name = city["city"]
        check(f"{name}: leads", city["leads"], one(
            db, "SELECT COUNT(*) FROM leads WHERE city = ?", (name,)))
        check(f"{name}: prospects", city["prospects"], one(
            db, "SELECT COUNT(*) FROM leads WHERE city = ? "
                "AND web_status IN (?, ?, ?, ?)", (name, *weak)))
        check(f"{name}: contactable", city["contactable"], one(
            db, "SELECT COUNT(*) FROM leads WHERE city = ? "
                "AND COALESCE(phone_norm, '') <> '' AND COALESCE(closed, 0) = 0",
            (name,)))
        check(f"{name}: messaged", city["messaged"], one(
            db, "SELECT COUNT(*) FROM leads l WHERE l.city = ? AND COALESCE("
                "(SELECT attempt_count FROM outreach o "
                " WHERE o.place_id = l.place_id), 0) > 0", (name,)))
        check(f"{name}: replied", city["replied"], one(
            db, "SELECT COUNT(*) FROM leads l WHERE l.city = ? AND EXISTS "
                "(SELECT 1 FROM messages m WHERE m.place_id = l.place_id "
                " AND m.direction = 'in')", (name,)))
        check(f"{name}: won", city["won"], one(
            db, "SELECT COUNT(*) FROM leads l WHERE l.city = ? AND "
                "(SELECT status FROM outreach o WHERE o.place_id = l.place_id)"
                " = 'won'", (name,)))
    check("cities cover every lead", sum(c["leads"] for c in out["cities"]),
          one(db, "SELECT COUNT(*) FROM leads"))

    # Every message, with its outreach day worked out in Python rather than
    # by SQLite's date modifiers. The day rolls over at `day_start_hour`, not
    # at midnight, and that is now part of what these numbers mean - so the
    # second route has to apply the same rule by a different mechanism, or it
    # is reconciling a different quantity and proving nothing.
    shift = dt.timedelta(hours=config.day_start_hour())
    msgs = [
        {"place_id": r["place_id"], "direction": r["direction"],
         "classified": r["classified"],
         "day": (dt.datetime.fromisoformat(r["created_at"]) - shift).date()}
        for r in db.execute(
            "SELECT place_id, direction, classified, created_at FROM messages")
    ]

    def within(lo: dt.date, hi: dt.date, direction: str,
               labels: tuple | None = None) -> list[dict]:
        """Messages in [lo, hi), one direction, optionally one label set."""
        return [m for m in msgs
                if lo <= m["day"] < hi and m["direction"] == direction
                and (labels is None or m["classified"] in labels)]

    start = dt.date.fromisoformat(out["week"]["start"])
    # Bounded at both ends. Open-ended, a row dated into the future counted as
    # this week for ever, and the weekly bars - which are bucketed - would
    # have disagreed with the tile above them for as long as it existed.
    end = dt.date.fromisoformat(out["week"]["end"])
    check("week: is seven days", (end - start).days, 7)
    check("week: sent", out["week"]["sent"], len(within(start, end, "out")))
    check("week: businesses", out["week"]["businesses"],
          len({m["place_id"] for m in within(start, end, "out")}))
    check("week: replied", out["week"]["replied"],
          len({m["place_id"] for m in within(start, end, "in")}))
    check("week: positive", out["week"]["positive"],
          len({m["place_id"] for m in within(start, end, "in", POSITIVE)}))

    # The series, bucket by bucket, against a plain seven-day range rather
    # than SQLite's `weekday 0` arithmetic.
    for bucket in out["weekly"]:
        first = dt.date.fromisoformat(bucket["week"])
        last = first + dt.timedelta(days=7)
        check(f"weekly {bucket['week']}: sent", bucket["sent"],
              len(within(first, last, "out")))
        check(f"weekly {bucket['week']}: businesses", bucket["businesses"],
              len({m["place_id"] for m in within(first, last, "out")}))
        check(f"weekly {bucket['week']}: replied", bucket["replied"],
              len({m["place_id"] for m in within(first, last, "in")}))
    check("every Monday is a Monday",
          {dt.date.fromisoformat(b["week"]).weekday() for b in out["weekly"]},
          {0})

    # The phone, recomputed straight off `calls`, with the dispositions
    # written out here rather than imported - a test that imports the tuple
    # it is checking checks nothing.
    c = out["calls"]
    dispositions = ("callback", "permission", "not_picked", "not_interested")
    check("calls: dials ever", c["total"]["dials"],
          one(db, "SELECT COUNT(*) FROM calls"))
    for key in dispositions:
        check(f"calls: {key} ever", c["total"][key], one(
            db, "SELECT COUNT(*) FROM calls WHERE outcome = ?", (key,)))
    check("calls: the dispositions account for every row",
          sum(c["total"][k] for k in dispositions), c["total"]["dials"])

    check("calls: dials today", c["today"]["dials"], one(
        db, "SELECT COUNT(*) FROM calls WHERE day = ?", (c["day"],)))
    for key in dispositions:
        check(f"calls today: {key}", c["today"][key], one(
            db, "SELECT COUNT(*) FROM calls WHERE day = ? AND outcome = ?",
            (c["day"], key)))
    # Bounded at both ends, like the message week above it. A row dated into
    # the future counting as this week for ever is what this catches.
    check("calls: dials this week", c["week"]["dials"], one(
        db, "SELECT COUNT(*) FROM calls WHERE day >= ? AND day < ?",
        (c["week"]["start"], c["week"]["end"])))

    for bucket in c["daily"]:
        check(f"calls {bucket['day']}: dials", bucket["dials"], one(
            db, "SELECT COUNT(*) FROM calls WHERE day = ?", (bucket["day"],)))
    check("calls: fourteen consecutive days ending today",
          [b["day"] for b in c["daily"]],
          [(dt.date.fromisoformat(c["day"]) - dt.timedelta(days=n)).isoformat()
           for n in range(13, -1, -1)])

    # A lead's call state is its newest row. Recomputed by ordering in Python
    # rather than by the module's MAX(id) join, because two calls logged in
    # the same second are the exact case that rule exists for.
    latest: dict[str, str] = {}
    for r in db.execute("SELECT place_id, outcome FROM calls ORDER BY id"):
        latest[r["place_id"]] = r["outcome"]

    def callable_lead(pid: str) -> bool:
        return bool(one(
            db, "SELECT COUNT(*) FROM leads WHERE place_id = ? "
                "AND COALESCE(phone_norm, '') <> '' AND COALESCE(closed, 0) = 0",
            (pid,)))

    check("calls: businesses ever rung", c["pool"]["called"],
          len([p for p in latest if callable_lead(p)]))
    check("calls: crossed out", c["pool"]["crossed"],
          len([p for p, o in latest.items() if o == "not_interested"
               and one(db, "SELECT COUNT(*) FROM leads WHERE place_id = ?",
                       (p,))]))
    check("calls: callable minus called is what is left",
          c["pool"]["callable"] - c["pool"]["called"], c["pool"]["left"])

    # Where the dialling happened. Recomputed per city with its own pair of
    # statements, then added up: a breakdown that does not sum to the tile
    # above it is two different claims about the same afternoon, and it is
    # the sort of disagreement nobody notices until they are quoting one of
    # the two numbers at somebody.
    cities = {row["city"]: row for row in c["cities"]}
    check("calls by city: every city with leads is listed",
          sorted(cities),
          sorted(r["city"] for r in db.execute(
              "SELECT DISTINCT city FROM leads")))
    for name, row in cities.items():
        for key in ("dials", *dispositions):
            want = one(
                db,
                "SELECT COUNT(*) FROM calls c JOIN leads l "
                "    ON l.place_id = c.place_id "
                " WHERE l.city = ?" + ("" if key == "dials"
                                       else " AND c.outcome = ?"),
                (name,) if key == "dials" else (name, key))
            check(f"calls in {name}: {key}", row[key], want)
        check(f"calls in {name}: today's dials", row["today"], one(
            db, "SELECT COUNT(*) FROM calls c JOIN leads l "
                "    ON l.place_id = c.place_id "
                " WHERE l.city = ? AND c.day = ?", (name, c["day"])))
        # Businesses, not dials - the other half of the card, and the half a
        # single query would have had to DISTINCT on and the first half not.
        check(f"calls in {name}: leads", row["leads"], one(
            db, "SELECT COUNT(*) FROM leads WHERE city = ?", (name,)))
        check(f"calls in {name}: callable", row["callable"], one(
            db, "SELECT COUNT(*) FROM leads WHERE city = ? "
                "  AND COALESCE(phone_norm, '') <> '' "
                "  AND COALESCE(closed, 0) = 0", (name,)))
        check(f"calls in {name}: businesses rung", row["called"], one(
            db, "SELECT COUNT(DISTINCT c.place_id) FROM calls c "
                "  JOIN leads l ON l.place_id = c.place_id "
                " WHERE l.city = ? AND COALESCE(l.phone_norm, '') <> '' "
                "   AND COALESCE(l.closed, 0) = 0", (name,)))
        check(f"calls in {name}: left is callable minus rung",
              row["left"], max(0, row["callable"] - row["called"]))
        check(f"calls in {name}: crossed out", row["crossed"],
              len([p for p, o in latest.items() if o == "not_interested"
                   and one(db, "SELECT COUNT(*) FROM leads "
                               " WHERE place_id = ? AND city = ?",
                           (p, name))]))

    for key in ("dials", *dispositions):
        check(f"calls by city: {key} sums to the total",
              sum(r[key] for r in c["cities"]), c["total"][key])
    for key in ("callable", "called", "left", "crossed"):
        check(f"calls by city: {key} sums to the pool",
              sum(r[key] for r in c["cities"]), c["pool"][key])
    check("calls by city: today's dials sum to today's",
          sum(r["today"] for r in c["cities"]), c["today"]["dials"])

    # The target: recomputed from the table, with the fallback spelled out
    # rather than read back off the module that produced the number.
    row = db.execute("SELECT target FROM call_targets WHERE day = ?",
                     (c["day"],)).fetchone()
    check("calls: the day's target", c["target"]["target"],
          row["target"] if row else call_log.default_target())
    check("calls: set here, not assumed", c["target"]["source"],
          "set" if row else "default")
    check("calls: progress towards it is the day's dials",
          c["target"]["dials"], c["today"]["dials"])
    check("calls: what is left floors at zero", c["target"]["left"],
          max(0, c["target"]["target"] - c["today"]["dials"]))
    check("calls: hit means the dials reached it", c["target"]["hit"],
          c["today"]["dials"] >= c["target"]["target"])
    # A day nobody set one for falls back to the knob and writes nothing.
    quiet = (dt.date.fromisoformat(c["day"]) - dt.timedelta(days=400)).isoformat()
    check("calls: an untouched day uses the config default",
          call_log.target_for(db, quiet)["target"], call_log.default_target())
    check("calls: and stays unwritten", one(
        db, "SELECT COUNT(*) FROM call_targets WHERE day = ?", (quiet,)), 0)

    booked = [p for p, o in latest.items() if o == "callback"
              and callable_lead(p)
              and db.execute("SELECT callback_at FROM calls WHERE place_id = ? "
                             "ORDER BY id DESC LIMIT 1", (p,)).fetchone()[0]]
    check("calls: callbacks booked", c["callbacks"]["booked"], len(booked))
    check("calls: of those, the ones already due", c["callbacks"]["due"],
          len([p for p in booked
               if db.execute("SELECT callback_at FROM calls WHERE place_id = ? "
                             "ORDER BY id DESC LIMIT 1",
                             (p,)).fetchone()[0][:10] <= c["day"]]))

    today = out["day"]
    check("the dashboard's day is the outreach day, not the calendar one",
          today, config.work_day())
    for state in ("sent", "skipped", "pending", "expired"):
        check(f"today: {state}", out["today"][state], one(
            db, "SELECT COUNT(*) FROM queue_items WHERE day = ? AND state = ?",
            (today, state)))
    check("today: planned", out["today"]["planned"], one(
        db, "SELECT COUNT(*) FROM queue_items WHERE day = ?", (today,)))
    # The number the cap is enforced against, and the one that is NOT a count
    # of queue rows. A send whose row never flipped was invisible to the old
    # count; a night session crossing midnight reset it to zero mid-sitting.
    check("today: messages_sent", out["today"]["messages_sent"],
          len([m for m in msgs
               if m["direction"] == "out"
               and m["day"] == dt.date.fromisoformat(today)]))

    # Health, recomputed per business - bounded in time, and counting dated
    # evidence rather than the lead's current verdict.
    cap = out["cap"]
    window, days = cap["health"]["window"], cap["health"]["days"]
    floor = dt.date.today() - dt.timedelta(days=max(1, days))
    rows = db.execute(
        "SELECT place_id, block_flag, outcome, updated_at, last_touch_at "
        "  FROM outreach "
        " WHERE attempt_count > 0 AND last_touch_at IS NOT NULL "
        "   AND date(last_touch_at) >= date(?) "
        " ORDER BY last_touch_at DESC LIMIT ?",
        (floor.isoformat(), window)).fetchall()
    check("health: sends", cap["health"]["sends"], len(rows))

    def dated(value: str | None) -> bool:
        try:
            return dt.date.fromisoformat(str(value)[:10]) >= floor
        except (TypeError, ValueError):
            return False

    bad_labels = ("negative", "wrong_number")
    bad = 0
    for r in rows:
        # A reply you labelled badly is dated where it happened. An outcome
        # pressed without a reply has no message to date it, so the row's own
        # updated_at does the job - dropping that signal would make the rate
        # read healthier than the truth.
        reply = any(m["place_id"] == r["place_id"] and m["direction"] == "in"
                    and m["classified"] in bad_labels and m["day"] >= floor
                    for m in msgs)
        outcome = r["outcome"] in bad_labels and dated(
            r["updated_at"] or r["last_touch_at"])
        if r["block_flag"] or reply or outcome:
            bad += 1
    check("health: bad", cap["health"]["bad"], bad)

    # The ramp is earned: weeks you sent in, not weeks since the first send.
    worked = {m["day"] - dt.timedelta(days=m["day"].weekday())
              for m in msgs if m["direction"] == "out"}
    check("cap: weeks worked", cap["weeks_worked"], len(worked))
    check("cap: steps earned",
          cap["weeks"], 0 if cap["rested"] else max(0, len(worked) - 1))
    check("cap: is base plus the steps, under the ceiling",
          cap["cap"],
          cap["base"] if cap["health"]["held"]
          else min(cap["ceiling"], cap["base"] + cap["step"] * cap["weeks"]))

    check("health: the dashboard's rate is the queue builder's rate",
          out["cap"], day_queue.cap_for(db))


def main() -> int:
    monday = dt.date.fromisoformat(stats.week_start())
    work = tempfile.mkdtemp(prefix="cockpit_stats_")
    try:
        db = build_fixture(os.path.join(work, "leads.db"), monday)
        try:
            print(f"fixture: 7 leads, week of {monday}")
            test_fixture(db, monday)
            reconcile(db, "the fixture")
        finally:
            db.close()

        if os.path.exists(REAL_DB):
            real = connect(REAL_DB)
            try:
                reconcile(real, os.path.relpath(REAL_DB, ROOT))
            finally:
                real.close()
        else:
            print(f"\n(no {REAL_DB} - skipped the live reconciliation)")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print()
    if failures:
        print(f"FAILED ({len(failures)}):\n  - " + "\n  - ".join(failures))
        return 1
    print("all good - every dashboard number matches a second query")
    return 0


if __name__ == "__main__":
    sys.exit(main())
