"""What's actually in leads.db, and whether the field mapping still holds.

    python -m cockpit.inspect_db

Run this after any lead-generator change. If a column gets renamed in
src/store.py the mapping in config.py goes stale silently - every message
would just lose a personalising fact rather than crash. This is the check
that makes that loud.
"""

from __future__ import annotations

import sys
from collections import Counter

from .config import DB_PATH, FIELDS, LEADS_TABLE
from .db import WEAK_WEB, connect


def main(db_path: str = DB_PATH) -> int:
    db = connect(db_path)
    try:
        tables = [r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        print(f"\n{db_path}")
        print(f"tables: {', '.join(tables) or '(none)'}")

        if LEADS_TABLE not in tables:
            print(f"\nNo `{LEADS_TABLE}` table - run run.py first.")
            return 1

        columns = {r[1]: r[2] for r in db.execute(f"PRAGMA table_info({LEADS_TABLE})")}
        total = db.execute(f"SELECT COUNT(*) FROM {LEADS_TABLE}").fetchone()[0]

        print(f"\n{LEADS_TABLE}: {total} rows, {len(columns)} columns")

        # -- the mapping, and whether every target still exists --------------
        print("\nfield mapping (cockpit -> column):")
        broken = []
        for name, col in FIELDS.items():
            if col in columns:
                blank = db.execute(
                    f"SELECT COUNT(*) FROM {LEADS_TABLE} "
                    f"WHERE {col} IS NULL OR {col} = ''").fetchone()[0]
                filled = total - blank
                pct = (100 * filled / total) if total else 0
                print(f"  {name:<15} -> {col:<12} {filled:>4}/{total} filled ({pct:.0f}%)")
            else:
                broken.append((name, col))
                print(f"  {name:<15} -> {col:<12} *** MISSING ***")

        unmapped = sorted(set(columns) - set(FIELDS.values()))
        if unmapped:
            print(f"\ncolumns not mapped (fine, just unused): {', '.join(unmapped)}")

        # -- the pool -------------------------------------------------------
        rows = [dict(r) for r in db.execute(f"SELECT * FROM {LEADS_TABLE}")]
        pool = [r for r in rows
                if r.get(FIELDS["phone_digits"])
                and not r.get(FIELDS["closed"])
                and r.get(FIELDS["chain"]) != "Yes"]
        prospects = [r for r in pool if r.get(FIELDS["web_status"]) in WEAK_WEB]

        print(f"\nmessageable: {len(pool)} of {total} "
              f"(has phone, open, not a chain)")
        print(f"  of those, weak or no website: {len(prospects)}")
        for status, n in Counter(r.get(FIELDS["web_status"]) or "?"
                                 for r in pool).most_common():
            print(f"    {status:<14} {n}")
        print("\n  by city and category:")
        for (city, cat), n in Counter(
                (r.get(FIELDS["city"]), r.get(FIELDS["category"])) for r in pool
        ).most_common():
            print(f"    {city} / {cat}: {n}")

        # -- cockpit tables --------------------------------------------------
        print("\ncockpit tables:")
        for table in ("outreach", "messages"):
            if table in tables:
                n = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                print(f"  {table}: {n} rows")
            else:
                print(f"  {table}: not created - run `python -m cockpit.migrate`")
        print()

        if broken:
            print("MAPPING IS BROKEN. Fix FIELDS in cockpit/config.py:")
            for name, col in broken:
                print(f"  {name} points at `{col}`, which no longer exists")
            print()
            return 1
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
