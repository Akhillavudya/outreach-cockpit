"""Read leads out of leads.db through the field mapping.

Read-only by construction: nothing in this module writes, and the only
tables the cockpit ever writes to are the two it creates itself. If you
find yourself adding an UPDATE against `leads` here, that's the guardrail
being crossed.
"""

from __future__ import annotations

import sqlite3

from . import calls as call_log, notes as lead_notes
from .config import DB_PATH, FIELDS, LEADS_TABLE, work_day

# Leads with none of these can't be worked: no phone means no WhatsApp,
# closed means nobody is there, chain means the decision isn't local.
WEAK_WEB = {"None", "Social Only", "Free Builder", "Dead Site"}

# The same set, ordered, for use as SQL parameters. A set's iteration order is
# not guaranteed stable across runs, and a query's text should be.
WEAK_WEB_SQL = tuple(sorted(WEAK_WEB))
# The `?, ?, ?, ?` that goes with it. Public because `stats.py` counts
# prospects the same way this module filters them, and two hand-written copies
# of "what counts as weak" is exactly how a dashboard starts lying.
WEAK_IN = ", ".join("?" * len(WEAK_WEB_SQL))


def connect(path: str = DB_PATH) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    # A scrape started from the UI is a second process writing to this file.
    # Waiting five seconds for its transaction beats showing "database is
    # locked" for something that would have cleared in 50ms.
    db.execute("PRAGMA busy_timeout = 5000")
    return db


def to_lead(row: sqlite3.Row) -> dict:
    """One database row -> cockpit-shaped dict, via the mapping."""
    keys = row.keys()
    lead = {name: (row[col] if col in keys else None)
            for name, col in FIELDS.items()}
    lead["issues"] = [i.strip() for i in (lead.get("web_issues") or "").split(",")
                      if i.strip()]
    lead["is_prospect"] = (lead.get("web_status") or "") in WEAK_WEB
    return lead


def messageable(db: sqlite3.Connection, city: str | None = None,
                limit: int | None = None) -> list[dict]:
    """Leads that could actually receive a WhatsApp message.

    The filters here are physical, not strategic - a lead without a number
    cannot be messaged at all. Who is worth messaging today is the queue
    builder's decision in phase 2, not this function's.
    """
    where = [f"{FIELDS['phone_digits']} <> ''",
             f"COALESCE({FIELDS['closed']}, 0) = 0"]
    params: list = []
    if city:
        where.append(f"{FIELDS['city']} = ? COLLATE NOCASE")
        params.append(city)

    sql = f"SELECT * FROM {LEADS_TABLE} WHERE {' AND '.join(where)}"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return [to_lead(r) for r in db.execute(sql, params)]


def by_place_id(db: sqlite3.Connection, place_id: str) -> dict | None:
    row = db.execute(
        f"SELECT * FROM {LEADS_TABLE} WHERE {FIELDS['place_id']} = ?",
        (place_id,),
    ).fetchone()
    return to_lead(row) if row else None


def city_counts(db: sqlite3.Connection) -> dict[str, int]:
    """How many leads each city already holds.

    The places editor shows this next to a city so removing one is a decision
    made with the number in front of you. Keyed casefolded, because the editor
    matches city names that way and `cities:` is hand-edited.
    """
    return {str(row["city"]).casefold(): row["n"] for row in db.execute(
        f"""SELECT {FIELDS['city']} AS city, COUNT(*) AS n
              FROM {LEADS_TABLE} GROUP BY 1""")}


def state_map() -> dict[str, str]:
    """City (casefolded) -> state, from `config.yaml`.

    Applied at read time and never stored on a lead. `states:` is cockpit-only
    metadata: the string in `cities:` is what becomes the Google Maps search
    term and what every scraped address is matched against, so folding a state
    into it would break both. Grouping by state is a thing the reader does.
    """
    # Imported here rather than at module scope: `places` hard-depends on
    # PyYAML and `migrate.py` imports this module, and a migration that
    # cannot run without yaml installed is a migration that fails at the one
    # moment you most need it to work.
    from .places import places as configured
    out: dict[str, str] = {}
    for entry in configured():
        if entry.get("state"):
            out[str(entry["city"]).casefold()] = str(entry["state"])
    return out


def leads_columns(db: sqlite3.Connection) -> list[tuple]:
    """PRAGMA table_info(leads) - used by migrate.py to prove it changed nothing."""
    return [tuple(r) for r in db.execute(f"PRAGMA table_info({LEADS_TABLE})")]


# ---------------------------------------------------------------------------
# Browsing: the tree, the filtered list, and one lead in full.
#
# These deliberately do NOT apply the `messageable` filter. 60 of the 215 rows
# have no phone number, and a browser that silently hides a quarter of what was
# scraped is a browser you stop trusting. Physical workability is a column and
# a filter here, not a precondition.
# ---------------------------------------------------------------------------

# Statuses that mean this lead has been worked at least once. `queued` is not
# among them: being on today's list is not the same as having been messaged.
TOUCHED = ("sent", "replied", "won", "cold", "dnc")
_TOUCHED_IN = ", ".join("?" * len(TOUCHED))

# Left-joined so a lead with no outreach row - which is all of them until
# phase D - reads as `new` rather than as NULL.
_OUTREACH_COLS = """
    COALESCE(o.status, 'new')     AS outreach_status,
    o.outcome                     AS outreach_outcome,
    COALESCE(o.attempt_count, 0)  AS attempts,
    o.last_touch_at               AS last_touch_at,
    o.next_followup_at            AS next_followup_at,
    COALESCE(o.block_flag, 0)     AS block_flag,
    o.archived_at                 AS archived_at
"""

# The newest call per lead, joined onto every browsing query. Comes from
# `calls.py` rather than being written again here: the Leads table strikes a
# lead out on what the last call said, and `queue.py` refuses to offer it on
# the same verdict. Two hand-written copies of that is how a lead crossed out
# on one page comes back on another.
_CALLS_JOIN = call_log.LATEST_JOIN
_CALL_COLS = call_log.LATEST_COLS

# The pinned note, joined the same way and for the same reason: it is the
# thing you read before dialling, so it has to arrive with the row rather
# than behind a second request per lead.
_NOTE_JOIN = lead_notes.JOIN
_NOTE_COLS = lead_notes.COLS


# "could physically receive a WhatsApp message", as a SQL fragment expecting
# the leads table aliased `l`. Public for the same reason WEAK_IN is.
CONTACTABLE = (f"COALESCE(l.{FIELDS['phone_digits']}, '') <> '' "
               f"AND COALESCE(l.{FIELDS['closed']}, 0) = 0")

# Whitelist, not interpolation: `sort` arrives from a query string.
#
# `priority` is the same ordering the list page has always used - chains last
# because the decision isn't local, then leads whose web presence is weak,
# then whoever has the most reviews to lose. NULLs sort as zero throughout so
# an unrated lead lands at the bottom rather than at an arbitrary end.
SORTS: dict[str, str] = {
    "priority": (f"(l.{FIELDS['chain']} = 'Yes'), "
                 f"(COALESCE(l.{FIELDS['web_status']}, '') NOT IN ({WEAK_IN})), "
                 f"COALESCE(l.{FIELDS['review_count']}, 0) DESC"),
    "name": f"l.{FIELDS['business_name']} COLLATE NOCASE",
    "reviews": f"COALESCE(l.{FIELDS['review_count']}, 0) DESC",
    "rating": (f"COALESCE(l.{FIELDS['rating']}, 0) DESC, "
               f"COALESCE(l.{FIELDS['review_count']}, 0) DESC"),
    "recent": f"l.{FIELDS['last_updated']} DESC",
    "area": f"l.{FIELDS['area']} COLLATE NOCASE",
}


def to_outreach(row: sqlite3.Row) -> dict:
    """The outreach half of a joined row. Always present, even when the lead
    has never been touched - the UI shouldn't have to handle two shapes."""
    keys = row.keys()
    return {
        "status": row["outreach_status"] if "outreach_status" in keys else "new",
        "outcome": row["outreach_outcome"] if "outreach_outcome" in keys else None,
        "attempts": row["attempts"] if "attempts" in keys else 0,
        "last_touch_at": row["last_touch_at"] if "last_touch_at" in keys else None,
        "next_followup_at": (row["next_followup_at"]
                             if "next_followup_at" in keys else None),
        "blocked": bool(row["block_flag"]) if "block_flag" in keys else False,
        "archived": bool(row["archived_at"]) if "archived_at" in keys else False,
    }


def tree(db: sqlite3.Connection) -> list[dict]:
    """Every city, every category, with the counts the tabs and section
    headers show.

    One GROUP BY over the whole table with no WHERE clause, so these numbers
    are `SELECT city, category, COUNT(*)` by construction - which is exactly
    what phase C is required to match.
    """
    sql = f"""
        SELECT l.{FIELDS['city']}                    AS city,
               COALESCE(l.{FIELDS['category']}, '')  AS category,
               COUNT(*)                              AS total,
               SUM(COALESCE(l.{FIELDS['web_status']}, '') IN ({WEAK_IN}))       AS prospects,
               SUM(CASE WHEN {CONTACTABLE} THEN 1 ELSE 0 END)     AS contactable,
               SUM(COALESCE(o.status, 'new') IN ({_TOUCHED_IN}))   AS touched
          FROM {LEADS_TABLE} l
          LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}
         GROUP BY 1, 2
    """
    params = [*WEAK_WEB_SQL, *TOUCHED]

    states = state_map()
    cities: dict[str, dict] = {}
    for row in db.execute(sql, params):
        city = cities.setdefault(row["city"], {
            "city": row["city"],
            # From config.yaml, not from the row - there is no state column
            # in `leads` and there is never going to be one. None means the
            # city predates the `states:` block, which the Generate page
            # offers to fix inline.
            "state": states.get(str(row["city"]).casefold()),
            "total": 0, "prospects": 0,
            "contactable": 0, "touched": 0, "categories": [],
        })
        for key in ("total", "prospects", "contactable", "touched"):
            city[key] += row[key] or 0
        city["categories"].append({
            "name": row["category"] or "Uncategorised",
            "total": row["total"],
            "prospects": row["prospects"] or 0,
            "contactable": row["contactable"] or 0,
            "touched": row["touched"] or 0,
        })

    out = sorted(cities.values(), key=lambda c: -c["total"])
    for city in out:
        city["categories"].sort(key=lambda c: -c["total"])
    return out


def cities_in(state: str) -> list[str]:
    """Every configured city under this state, spelled as `cities:` spells it.

    Not derived from `state_map`, whose keys are casefolded for lookup - a
    caller that puts these in front of a person wants `Shillong`.
    """
    from .places import places as configured
    wanted = (state or "").casefold()
    return [p["city"] for p in configured()
            if (p.get("state") or "").casefold() == wanted]


def _filters(city: str | None, category: str | None, web: str | None,
             status: str | None, q: str | None,
             contactable: bool, archived: bool = False,
             state: str | None = None,
             call: str | None = None) -> tuple[list[str], list]:
    """WHERE fragments and their parameters. Every value is bound, never
    formatted in - `q` in particular is whatever was typed in the search box."""
    where: list[str] = []
    params: list = []

    # Archived is a visibility switch, not a status: hidden by default so a
    # lead someone set aside for later doesn't clutter today's browsing, but
    # never gone - the same query with `archived=True` is the whole list.
    where.append("o.archived_at IS NOT NULL" if archived else "o.archived_at IS NULL")

    if city:
        where.append(f"l.{FIELDS['city']} = ? COLLATE NOCASE")
        params.append(city)
    elif state:
        # There is no state column to filter on, so this expands to the list
        # of cities configured under it. A state with no cities tagged yet
        # matches nothing, which is the honest answer - `1 = 0` rather than
        # quietly returning everything.
        names = cities_in(state)
        if not names:
            where.append("1 = 0")
        else:
            marks = ", ".join("?" * len(names))
            where.append(f"l.{FIELDS['city']} COLLATE NOCASE IN ({marks})")
            params.extend(names)
    if category:
        where.append(f"COALESCE(l.{FIELDS['category']}, '') = ? COLLATE NOCASE")
        params.append(category)

    if web == "prospect":
        where.append(f"COALESCE(l.{FIELDS['web_status']}, '') IN ({WEAK_IN})")
        params.extend(WEAK_WEB_SQL)
    elif web == "has_site":
        where.append(f"COALESCE(l.{FIELDS['web_status']}, '') "
                     f"NOT IN ({WEAK_IN})")
        params.extend(WEAK_WEB_SQL)
    elif web:
        where.append(f"COALESCE(l.{FIELDS['web_status']}, '') = ?")
        params.append(web)

    if status:
        where.append("COALESCE(o.status, 'new') = ?")
        params.append(status)

    if contactable:
        where.append(f"({CONTACTABLE})")

    # What the phone last said. `uncalled` is its own value rather than an
    # empty string, because "nobody has rung this yet" is the most useful
    # filter on the page - it is the list you work down.
    if call == "uncalled":
        where.append("lc.outcome IS NULL")
    elif call == "called":
        where.append("lc.outcome IS NOT NULL")
    elif call == "due":
        # The outreach day, not `date('now')`: everything else in this
        # codebase rolls over at 5am, and a filter that disagreed would drop
        # a callback off the list four hours before the dashboard did.
        where.append("lc.outcome = 'callback' AND lc.callback_at IS NOT NULL "
                     "AND date(lc.callback_at) <= date(?)")
        params.append(work_day())
    elif call:
        where.append("lc.outcome = ?")
        params.append(call)

    if q and q.strip():
        # LIKE with an escape, so a business called "Cut & Style 100%" is
        # searchable rather than matching everything.
        needle = "%" + q.strip().replace("\\", "\\\\")\
                                .replace("%", "\\%").replace("_", "\\_") + "%"
        cols = [FIELDS["business_name"], FIELDS["area"],
                FIELDS["phone_display"], FIELDS["phone_digits"]]
        where.append("(" + " OR ".join(
            f"COALESCE(l.{c}, '') LIKE ? ESCAPE '\\'" for c in cols) + ")")
        params.extend([needle] * len(cols))

    return where, params


def search(db: sqlite3.Connection, *, city: str | None = None,
           category: str | None = None, web: str | None = None,
           status: str | None = None, q: str | None = None,
           contactable: bool = False, archived: bool = False,
           state: str | None = None, call: str | None = None,
           sort: str = "priority", page: int = 1, per_page: int = 200) -> dict:
    """A page of leads, with the total the filters actually match.

    The total is counted, not inferred from the page - "showing 200 of 215"
    is only true if something counted the 215.

    `state` is the wider version of `city` and is ignored when a city is
    given, because a city already names exactly one state.
    """
    where, params = _filters(city, category, web, status, q, contactable,
                             archived, state, call)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    joined = (f"FROM {LEADS_TABLE} l "
              f"LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']} "
              f"{_CALLS_JOIN} {_NOTE_JOIN} "
              f"{clause}")

    total = db.execute(f"SELECT COUNT(*) {joined}", params).fetchone()[0]

    order = SORTS.get(sort, SORTS["priority"])
    order_params = list(WEAK_WEB_SQL) if sort == "priority" else []
    # A stable tiebreak, or two leads with identical ratings can swap places
    # between pages and one of them is then never shown.
    order += f", l.{FIELDS['business_name']} COLLATE NOCASE"

    per_page = max(1, min(int(per_page), 500))
    page = max(1, int(page))
    rows = db.execute(
        f"SELECT l.*, {_OUTREACH_COLS}, {_CALL_COLS}, {_NOTE_COLS} {joined} "
        f"ORDER BY {order} "
        f"LIMIT ? OFFSET ?",
        [*params, *order_params, per_page, (page - 1) * per_page],
    ).fetchall()

    leads = []
    for row in rows:
        lead = to_lead(row)
        lead["outreach"] = to_outreach(row)
        lead["calls"] = call_log.to_calls(row)
        lead["note"] = lead_notes.to_note(row)
        leads.append(lead)
    return {"total": total, "page": page, "per_page": per_page, "leads": leads}


# ---------------------------------------------------------------------------
# Coverage
#
# A lead count per city says how much you have. It does not say where the next
# five hundred are, and those are different questions: Devarakonda has 6 leads
# across 1 locality and Shillong has 219 across 24. One of those is finished
# and one has barely started, and the counts alone make them look like the
# same kind of thin.
#
# So this joins three things that already exist and were never put side by
# side - the localities in config.yaml, the leads in the database, and the
# runs that produced them.
# ---------------------------------------------------------------------------

def coverage(db: sqlite3.Connection) -> list[dict]:
    """Per city: what is configured, what has been swept, and what came back.

    Reads only. `localities` and `state` come from config.yaml, the counts
    from `leads`, the sweep history from `runs` - nothing here is stored a
    second time, so none of it can disagree with the pages that show it
    separately.
    """
    from .places import places as configured

    rows = {str(r["city"]).casefold(): r for r in db.execute(
        f"""SELECT {FIELDS['city']}                          AS city,
                   COUNT(*)                                  AS leads,
                   COUNT(DISTINCT COALESCE({FIELDS['area']}, ''))
                                                             AS areas_seen,
                   COUNT(DISTINCT COALESCE({FIELDS['category']}, ''))
                                                             AS categories_seen,
                   SUM(COALESCE({FIELDS['web_status']}, '') IN ({WEAK_IN}))
                                                             AS prospects,
                   MAX({FIELDS['last_updated']})             AS last_lead_at
              FROM {LEADS_TABLE} GROUP BY 1""", WEAK_WEB_SQL)}

    # The last run per city that actually finished, and what it was. A
    # cancelled or failed sweep is not a sweep - saying a city was "last done
    # on the 4th" because a run died at locality 2 that day is the kind of
    # wrong that costs you a week of not looking at it.
    swept = {str(r["city"]).casefold(): r for r in db.execute(
        """SELECT city, MAX(started_at) AS at, COUNT(*) AS runs
             FROM runs WHERE status = 'done' GROUP BY city COLLATE NOCASE""")}

    out = []
    for entry in configured():
        city = entry["city"]
        key = city.casefold()
        row = rows.get(key)
        areas = entry.get("localities") or []
        leads = int(row["leads"]) if row else 0
        last = swept.get(key)
        out.append({
            "city": city,
            "state": entry.get("state"),
            "localities": len(areas),
            "leads": leads,
            "prospects": int(row["prospects"] or 0) if row else 0,
            # Localities that produced at least one lead, against localities
            # configured. `areas_seen` counts what the scraper actually
            # labelled a lead with, which is the only evidence a locality was
            # ever reached.
            "areas_seen": int(row["areas_seen"]) if row else 0,
            "categories_seen": int(row["categories_seen"]) if row else 0,
            # The number that ranks the work: a city averaging two leads per
            # locality is thin because it was barely swept, not because the
            # businesses aren't there. None when there are no localities at
            # all, because dividing by a city-wide search is meaningless.
            "per_locality": round(leads / len(areas), 1) if areas else None,
            "last_swept_at": last["at"] if last else None,
            "sweeps": int(last["runs"]) if last else 0,
            "last_lead_at": row["last_lead_at"] if row else None,
        })

    # Cities with leads that are no longer in config.yaml - removed from the
    # picker but still in the database. Listed rather than hidden: 40 leads
    # you can't rescrape is a thing to know about.
    known = {e["city"].casefold() for e in configured()}
    for key, row in rows.items():
        if key not in known:
            out.append({
                "city": row["city"], "state": None, "localities": 0,
                "leads": int(row["leads"]),
                "prospects": int(row["prospects"] or 0),
                "areas_seen": int(row["areas_seen"]),
                "categories_seen": int(row["categories_seen"]),
                "per_locality": None,
                "last_swept_at": (swept.get(key) or {})["at"]
                                 if key in swept else None,
                "sweeps": int(swept[key]["runs"]) if key in swept else 0,
                "last_lead_at": row["last_lead_at"],
                "unconfigured": True,
            })

    out.sort(key=lambda c: -c["leads"])
    return out


# ---------------------------------------------------------------------------
# The reply inbox
#
# Three lists, all reads. WhatsApp is where the conversation actually happens,
# so this side of it can only ever be a ledger: who you are waiting on, who is
# owed a follow-up today, and what has already been pasted in.
# ---------------------------------------------------------------------------

def awaiting_reply(db: sqlite3.Connection, limit: int = 100) -> list[dict]:
    """Businesses you have messaged that haven't been closed out.

    Most recently touched first, because a reply almost always belongs to the
    message you sent an hour ago. Each carries the last thing you said to it,
    so the row is enough to recognise the conversation without opening it.
    """
    rows = db.execute(
        f"""SELECT l.*, {_OUTREACH_COLS},
                   (SELECT body FROM messages m
                     WHERE m.place_id = l.{FIELDS['place_id']} AND m.direction = 'out'
                     ORDER BY m.created_at DESC, m.id DESC LIMIT 1)      AS last_out,
                   (SELECT COUNT(*) FROM messages m
                     WHERE m.place_id = l.{FIELDS['place_id']} AND m.direction = 'in')
                                                                        AS replies
              FROM {LEADS_TABLE} l
              JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}
             WHERE o.attempt_count > 0
               AND o.status NOT IN ('won', 'dnc')
             ORDER BY o.last_touch_at DESC
             LIMIT ?""", (int(limit),)).fetchall()

    out = []
    for row in rows:
        lead = to_lead(row)
        lead["outreach"] = to_outreach(row)
        lead["last_out"] = row["last_out"]
        lead["replies"] = row["replies"] or 0
        out.append(lead)
    return out


def followups_due(db: sqlite3.Connection, day: str, limit: int = 100) -> list[dict]:
    """Follow-ups due on or before `day`, oldest debt first.

    The same predicate the queue builder uses for its follow-up half, minus
    the CSV and cap logic - this is a list to look at, not a list to work.
    Reading it here rather than importing from `queue.py` keeps this module
    write-free and that one free of display concerns.
    """
    rows = db.execute(
        f"""SELECT l.*, {_OUTREACH_COLS}
              FROM {LEADS_TABLE} l
              JOIN outreach o ON o.place_id = l.{FIELDS['place_id']}
             WHERE o.status = 'sent'
               AND o.next_followup_at IS NOT NULL
               AND o.next_followup_at <= ?
               AND COALESCE(o.block_flag, 0) = 0
               AND {CONTACTABLE}
             ORDER BY o.next_followup_at, o.last_touch_at
             LIMIT ?""", (day, int(limit))).fetchall()

    out = []
    for row in rows:
        lead = to_lead(row)
        lead["outreach"] = to_outreach(row)
        out.append(lead)
    return out


def recent_replies(db: sqlite3.Connection, limit: int = 30) -> list[dict]:
    """Every inbound message that has been logged, newest first."""
    rows = db.execute(
        f"""SELECT m.id, m.place_id, m.body, m.classified, m.created_at,
                   l.{FIELDS['business_name']} AS name,
                   l.{FIELDS['area']}          AS area,
                   l.{FIELDS['city']}          AS city,
                   COALESCE(o.status, 'new')   AS status,
                   o.outcome                   AS outcome
              FROM messages m
              LEFT JOIN {LEADS_TABLE} l ON l.{FIELDS['place_id']} = m.place_id
              LEFT JOIN outreach o      ON o.place_id = m.place_id
             WHERE m.direction = 'in'
             ORDER BY m.created_at DESC, m.id DESC
             LIMIT ?""", (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def detail(db: sqlite3.Connection, place_id: str) -> dict | None:
    """One lead, its note, its outreach state, every dial, and everything
    ever said."""
    row = db.execute(
        f"SELECT l.*, {_OUTREACH_COLS}, {_CALL_COLS}, {_NOTE_COLS} "
        f"  FROM {LEADS_TABLE} l "
        f"LEFT JOIN outreach o ON o.place_id = l.{FIELDS['place_id']} "
        f"{_CALLS_JOIN} {_NOTE_JOIN} "
        f"WHERE l.{FIELDS['place_id']} = ?", (place_id,)).fetchone()
    if not row:
        return None

    lead = to_lead(row)
    lead["outreach"] = to_outreach(row)
    lead["calls"] = call_log.to_calls(row)
    lead["note"] = lead_notes.to_note(row)
    lead["call_log"] = call_log.history(db, place_id)
    lead["messages"] = [dict(m) for m in db.execute(
        """SELECT id, direction, body, classified, created_at
             FROM messages WHERE place_id = ? ORDER BY created_at, id""",
        (place_id,))]
    return lead
