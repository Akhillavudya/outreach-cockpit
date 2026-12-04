"""One category, one file — for when you want to work a single list on its own.

    python export_category.py --city Shillong --category "Salons & Spas"

Writes output/Shillong - Salons & Spas.xlsx: the same two-section layout as
the city workbook, but with only that category in it.

This is a copy, taken from the same data the city workbook is built from.
Notes you type into it do NOT come back on the next run - the merge is keyed
to output/<City>.xlsx and only reads that file. Work your notes there; use
this when you want one list to hand to someone, or to keep open on its own.
"""

from __future__ import annotations

import argparse
import os
import sys

import yaml

from src.backup import is_locked, snapshot
from src.excel.layout import DEFAULT_STATUS
from src.excel.reader import read_custom_lists, read_user_edits
from src.excel.writer import write_workbook
from src.store import GlobalList, Store, filter_and_dedupe
from src.util import whatsapp_url

from run import BACKUPS, DATA, OUTPUT, ROOT, _as_date, previous_workbook


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--city", required=True)
    parser.add_argument("--category", required=True)
    parser.add_argument("--out", help="override the output filename")
    parser.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as fh:
        config = yaml.safe_load(fh) or {}

    city, category = args.city.strip(), args.category.strip()
    path = args.out or os.path.join(OUTPUT, f"{city} - {category}.xlsx")
    os.makedirs(OUTPUT, exist_ok=True)

    if is_locked(path):
        raise SystemExit(f"\n{os.path.basename(path)} is open in Excel. Close it first.")

    # Read the city workbook so anything you've already typed comes along.
    source_file = previous_workbook(city)
    edits = read_user_edits(source_file)
    statuses, outcomes = read_custom_lists(source_file)

    # Read-only here: an export must never edit your permanent lists, so
    # nothing is added to them and nothing is saved back.
    donotcall = GlobalList(os.path.join(DATA, "donotcall.csv"))
    clients = GlobalList(os.path.join(DATA, "clients.csv"))

    message = config["agency"]["whatsapp_message"]
    store = Store(os.path.join(DATA, "leads.db"))
    try:
        merged = []
        for row in store.load_city(city):
            if (row.get("category") or "").strip().lower() != category.lower():
                continue
            lead = {**row, **edits.get(row["lead_id"], {}),
                    "_has_edits": bool(edits.get(row["lead_id"]))}
            lead["status"] = lead.get("status") or DEFAULT_STATUS
            lead["whatsapp_url"] = whatsapp_url(
                lead.get("phone"),
                message.format(name=lead.get("name", "there"), city=city))
            lead["last_updated"] = _as_date(lead.get("last_updated"))
            merged.append(lead)
    finally:
        store.close()

    if not merged:
        raise SystemExit(
            f"\nNothing stored for {category} in {city}. Categories have to match "
            f"config.yaml exactly - run this to collect them first:\n\n"
            f'    python run.py --city {city} --category "{category}"\n')

    keep, skipped = filter_and_dedupe(
        merged, donotcall, clients,
        skip_no_phone=config["filters"].get("skip_no_phone", True),
        skip_chains=config["filters"].get("skip_chains", True),
        city=city,
        known_cities=config.get("cities") or [])

    snapshot(path, BACKUPS)
    write_workbook(path, city, keep, skipped, [category],
                   pitches=config.get("pitches") or {},
                   statuses=statuses, outcomes=outcomes)

    no_site = sum(1 for lead in keep
                  if (lead.get("web_status") or "") in ("None", "Social Only"))
    print(f"\n  -> {path}")
    print(f"  {len(keep)} {category.lower()} — {no_site} with no website, "
          f"{len(keep) - no_site} with one ({len(skipped)} filtered out)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
