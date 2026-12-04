"""SQLite is the source of truth; Excel is the view you work in.

Keeping the canonical data here is what makes the workbook disposable and
therefore safe to rebuild on every run. Google's place_id is the identity -
names and phone numbers change, that doesn't.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import sqlite3

from .util import (address_elsewhere, instagram_handle, lead_id_for, name_key,
                   normalize_phone)

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    lead_id       TEXT PRIMARY KEY,
    place_id      TEXT UNIQUE,
    city          TEXT NOT NULL,
    category      TEXT,
    name          TEXT,
    phone         TEXT,
    phone_norm    TEXT,
    instagram     TEXT,
    website       TEXT,
    web_status    TEXT,
    web_issues    TEXT,
    rating        REAL,
    reviews       INTEGER,
    area          TEXT,
    address       TEXT,
    hours         TEXT,
    call_window   TEXT,
    maps_link     TEXT,
    chain         TEXT,
    closed        INTEGER DEFAULT 0,
    first_seen    TEXT,
    last_updated  TEXT
);
"""

# Columns added after that first CREATE TABLE IF NOT EXISTS, which is a no-op
# against a database that already has the table. `instagram` arrived with the
# rule that a business reachable only by DM is still a lead; a database from
# before it needs an explicit ALTER, and every row already in it gets NULL -
# correct, because those listings were never looked at for a handle.
_ADDED_COLUMNS = (("instagram", "TEXT"),)

# Indexes go in after the ALTERs, not with the table. An index over a column
# added by _ADDED_COLUMNS cannot be created until that column exists, and
# putting it in SCHEMA above makes opening an older database fail outright.
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_leads_city  ON leads(city);
CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone_norm);
CREATE INDEX IF NOT EXISTS idx_leads_insta ON leads(instagram);
"""

FIELDS = [
    "lead_id", "place_id", "city", "category", "name", "phone", "phone_norm",
    "instagram", "website", "web_status", "web_issues", "rating", "reviews", "area",
    "address", "hours", "call_window", "maps_link", "chain", "closed",
    "first_seen", "last_updated",
]

# On a re-scrape an empty value means "Google didn't show it this time",
# not "this business lost its phone number". Never let blanks overwrite
# something we already knew.
PRESERVE_IF_BLANK = [
    "category", "name", "phone", "phone_norm", "instagram", "website", "web_status",
    "rating", "reviews", "area", "address", "hours",
    "call_window", "maps_link", "chain",
]

# web_issues is the exception, and it can't sit in the list above. The
# website checker either runs over a business or it doesn't, and when it runs
# and finds nothing wrong it returns "" - which is a real answer, not a gap.
# Preserving that blank would leave "Site did not load" on the row of a
# business whose site is now fine, and you'd read it out on the call.
#
# web_status tells the two apart: it is always set when the check ran, and
# always blank when it was skipped.
WEB_ISSUES_SET = (
    "web_issues = CASE WHEN NULLIF(:web_status, '') IS NOT NULL "
    "THEN :web_issues ELSE web_issues END"
)


class Store:
    def __init__(self, db_path: str):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._add_missing_columns()
        self.db.executescript(INDEXES)
        self.db.commit()

    def _add_missing_columns(self) -> None:
        """Bring a database created before a column existed up to date.

        CREATE TABLE IF NOT EXISTS does nothing to a table that is already
        there, so a new column has to be ALTERed in by hand or every write
        after it fails.
        """
        have = {r[1] for r in self.db.execute("PRAGMA table_info(leads)")}
        for column, decl in _ADDED_COLUMNS:
            if column not in have:
                self.db.execute(f"ALTER TABLE leads ADD COLUMN {column} {decl}")

    def close(self) -> None:
        self.db.close()

    def upsert_many(self, leads: list[dict]) -> tuple[int, int]:
        """Insert new businesses, refresh ones we've seen. Returns (new, updated)."""
        today = dt.date.today().isoformat()
        new = updated = 0

        for lead in leads:
            place_id = lead.get("place_id")
            if not place_id:
                continue
            row = dict(lead)
            row["lead_id"] = lead_id_for(place_id)
            row["phone_norm"] = normalize_phone(row.get("phone"))
            row["instagram"] = instagram_handle(row.get("instagram"))
            row["last_updated"] = today
            row.setdefault("first_seen", today)
            row["closed"] = int(bool(row.get("closed")))

            exists = self.db.execute(
                "SELECT 1 FROM leads WHERE lead_id = ?", (row["lead_id"],)
            ).fetchone()

            values = {k: row.get(k) for k in FIELDS}
            if exists:
                sets = []
                for k in FIELDS:
                    if k in ("lead_id", "place_id", "first_seen"):
                        continue
                    if k == "web_issues":
                        sets.append(WEB_ISSUES_SET)
                    elif k in PRESERVE_IF_BLANK:
                        sets.append(f"{k} = COALESCE(NULLIF(:{k}, ''), {k})")
                    else:
                        sets.append(f"{k} = :{k}")
                self.db.execute(
                    f"UPDATE leads SET {', '.join(sets)} WHERE lead_id = :lead_id", values
                )
                updated += 1
            else:
                cols = ", ".join(FIELDS)
                marks = ", ".join(f":{k}" for k in FIELDS)
                self.db.execute(f"INSERT INTO leads ({cols}) VALUES ({marks})", values)
                new += 1

        self.db.commit()
        return new, updated

    def load_city(self, city: str) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM leads WHERE city = ? COLLATE NOCASE", (city,)
        ).fetchall()
        return [dict(r) for r in rows]

    def cities(self) -> list[str]:
        return [r[0] for r in self.db.execute(
            "SELECT DISTINCT city FROM leads ORDER BY city")]


# --------------------------------------------------------------------------
# Cross-city lists
# --------------------------------------------------------------------------

class GlobalList:
    """A CSV that outlives any single workbook.

    Do-not-call in particular has to be permanent and global: in a one-person
    agency your name is the brand, and ringing someone a second time after
    they've told you to stop is not something you get to take back.
    """

    HEADER = ["lead_id", "name", "phone", "city", "added_on", "note"]

    def __init__(self, path: str):
        self.path = path
        self.ids: set[str] = set()
        self.phones: set[str] = set()
        self._rows: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self.path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                self._rows.append(row)
                if row.get("lead_id"):
                    self.ids.add(row["lead_id"])
                phone = normalize_phone(row.get("phone"))
                if phone:
                    self.phones.add(phone)

    def contains(self, lead: dict) -> bool:
        if lead.get("lead_id") in self.ids:
            return True
        phone = normalize_phone(lead.get("phone"))
        return bool(phone) and phone in self.phones

    def add(self, lead: dict, note: str = "") -> bool:
        if self.contains(lead):
            return False
        self._rows.append({
            "lead_id": lead.get("lead_id", ""),
            "name": lead.get("name", ""),
            "phone": lead.get("phone", ""),
            "city": lead.get("city", ""),
            "added_on": dt.date.today().isoformat(),
            "note": note,
        })
        self.ids.add(lead.get("lead_id", ""))
        phone = normalize_phone(lead.get("phone"))
        if phone:
            self.phones.add(phone)
        return True

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=self.HEADER)
            writer.writeheader()
            writer.writerows(self._rows)


# --------------------------------------------------------------------------
# Filtering
# --------------------------------------------------------------------------

def filter_and_dedupe(
    leads: list[dict],
    donotcall: GlobalList,
    clients: GlobalList,
    skip_no_phone: bool = True,
    skip_chains: bool = True,
    city: str = "",
    known_cities: list[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Split into (call list, skipped-with-a-reason).

    Two rules that pull in opposite directions, both deliberate:

    - Do-not-call always wins. Those rows leave the call list entirely and
      show up on SKIPPED instead, so you keep the record without ever
      dialling the number again by accident.
    - Anything else you've written notes against stays. A WON row has to
      remain visible, both so you can see the deal and because the
      dashboard's won-value and conversion figures are summed from it.
    """
    keep: list[dict] = []
    skipped: list[dict] = []

    def drop(lead: dict, reason: str) -> None:
        skipped.append({**lead, "reason": reason})

    for lead in leads:
        touched = bool(lead.get("_has_edits"))

        if lead.get("closed"):
            drop(lead, "Permanently closed")
            continue
        if lead.get("status") == "Do Not Call" or donotcall.contains(lead):
            drop(lead, "You marked this Do Not Call")
            continue
        if not touched and clients.contains(lead):
            drop(lead, "Already a client")
            continue
        # Google widens a thin locality search into the next city. Catch it
        # here as well as at scrape time, so rows already in the database
        # from before the check existed stop showing up on the call list.
        elsewhere = ("" if touched
                     else address_elsewhere(lead.get("address"), city or lead.get("city", ""),
                                            known_cities))
        if elsewhere:
            drop(lead, f"In {elsewhere}, not {city or lead.get('city', '')}")
            continue
        if skip_chains and lead.get("chain") == "Yes" and not touched:
            drop(lead, "Chain / franchise — decisions aren't made locally")
            continue
        # No phone is only a dead end if there's no Instagram either. A
        # salon that lists nothing but an Instagram profile is still a lead
        # - the DM reaches the owner, it just isn't a call.
        if (skip_no_phone and not touched
                and not normalize_phone(lead.get("phone"))
                and not instagram_handle(lead.get("instagram"))):
            drop(lead, "No phone number and no Instagram")
            continue
        keep.append(lead)

    # One business, two Maps listings. Keep whichever you've already worked,
    # otherwise the better-reviewed one.
    #
    # Two passes, because the listings don't always agree with each other.
    # Matching numbers is the certain case. Matching names is the common one:
    # a shop with an old listing and a new one often has a different number
    # on each, and both were landing on the call list - the same owner
    # picking up twice in a morning, which is the fastest way to sound like
    # you don't know who you've already rung.
    unique = keep
    for key_of, reason in (
        (lambda x: normalize_phone(x.get("phone")), "Same number as {}"),
        (lambda x: instagram_handle(x.get("instagram")), "Same Instagram as {}"),
        (lambda x: name_key(x.get("name")), "Same business as {} (second Maps listing)"),
    ):
        best: dict[str, dict] = {}
        rest: list[dict] = []
        for lead in unique:
            key = key_of(lead)
            if not key:
                rest.append(lead)
                continue
            rival = best.get(key)
            if rival is None:
                best[key] = lead
                continue
            winner, loser = _pick(rival, lead)
            best[key] = winner
            drop(loser, reason.format(winner.get("name") or "another listing"))
        unique = rest + list(best.values())

    return unique, skipped


def _pick(a: dict, b: dict) -> tuple[dict, dict]:
    def rank(x: dict) -> tuple:
        return (bool(x.get("_has_edits")), x.get("reviews") or 0, len(x.get("name") or ""))
    return (a, b) if rank(a) >= rank(b) else (b, a)
