"""Lead Generator - one command per city and category.

    python run.py --city Shillong --category "Dental Clinics"
    python run.py --city Shillong --all-categories
    python run.py --city Shillong --rebuild-only

The order of operations matters and is the whole point:

    1. read your edits out of the existing workbook   <- before anything else
    2. scrape / enrich                                <- fresh data
    3. merge, with your columns winning
    4. back up the old file
    5. write the workbook

Steps 1 and 4 are why running this twice can't cost you your call notes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

import yaml

from src.backup import is_locked, snapshot
from src.enrich import website as web
from src.excel.layout import DEFAULT_STATUS
from src.excel.reader import read_custom_lists, read_user_edits
from src.excel.writer import write_workbook
from src.sources.base import Cache
from src.store import GlobalList, Store, filter_and_dedupe
from src.util import (address_elsewhere, area_from_address, best_call_window,
                      clean_hours, format_phone, instagram_handle, is_chain,
                      normalize_phone, slugify, whatsapp_url)

# Scraping a city takes minutes, so progress has to appear as it happens
# rather than in one lump at the end. utf-8 with replacement keeps a business
# name full of accents from killing a run on the Windows console.
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except (AttributeError, ValueError):
        pass

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
OUTPUT = os.path.join(ROOT, "output")
BACKUPS = os.path.join(ROOT, "backups")


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def make_source(config: dict):
    name = config["source"].get("name", "gmaps")
    if name == "gmaps":
        from src.sources.maps_scraper import MapsScraper
        return MapsScraper(
            headless=config["source"].get("headless", True),
            pace=config["source"].get("pace_seconds", 1.2),
        )
    if name == "places_api":
        raise SystemExit(
            "The Places API source isn't built yet - it's the planned upgrade for "
            "when you add Google Cloud billing. Set source.name back to 'gmaps'."
        )
    raise SystemExit(f"Unknown source '{name}' in config.yaml")


def localities_for(config: dict, city: str) -> list[str]:
    """The localities to sweep inside a city, or [] for one city-wide search."""
    listed = (config.get("localities") or {}).get(city) or []
    # A bare "-" in the YAML parses as None, and str(None) is a perfectly
    # searchable-looking "None" - drop those before they become a query.
    return [str(area).strip() for area in listed
            if area is not None and str(area).strip()]


def search_by_locality(source, cache, city: str, category: str, areas: list[str],
                       refresh: bool, per_area: int, cap: int) -> list[dict]:
    """Search each locality in turn and return the union.

    Google stops feeding a city-wide search long before it has shown you
    every business, so "Dental Clinics in Shillong" hands back a couple of
    dozen. Asking locality by locality gets past that ceiling. Each locality
    is cached on its own, so a run interrupted two hours in doesn't start
    over.
    """
    found: dict[str, dict] = {}
    todo: list[str] = []

    for area in areas:
        cached = None if refresh else cache.get(source.name, city, category, area)
        if cached is None:
            todo.append(area)
            continue
        for item in cached:
            found.setdefault(item.get("place_id") or item.get("name", ""), item)

    if found:
        print(f"    {len(found)} from cache across {len(areas) - len(todo)} localities")
    budget = cap - len(found)
    if not todo or budget <= 0:
        if todo:
            print(f"    already at the {cap} cap - raise max_per_category to sweep "
                  f"the other {len(todo)} localities")
        return list(found.values())

    def remember(area: str, rows: list[dict]) -> None:
        cache.put(source.name, city, category, rows, area)
        for item in rows:
            found.setdefault(item.get("place_id") or item.get("name", ""), item)

    print(f"    sweeping {len(todo)} localities")
    source.search(city, category, limit=budget, areas=todo,
                  per_area=per_area, skip_ids=set(found), on_area=remember)
    return list(found.values())


def collect(config: dict, city: str, categories: list[str], refresh: bool,
            limit: int | None = None) -> list[dict]:
    """Scrape (or reuse cached results) and normalise into store-shaped rows."""
    cache = Cache(os.path.join(DATA, "cache"), config["source"].get("cache_days", 7))
    source = make_source(config)
    chains = config.get("chain_names", [])
    known_cities = config.get("cities") or []
    areas = localities_for(config, city)
    per_area = config["source"].get("per_locality", 20)
    skip_no_phone = config["filters"].get("skip_no_phone", True)
    cap = limit or config["source"].get(
        "max_per_category" if areas else "limit", 400 if areas else 60)
    rows: list[dict] = []

    for category in categories:
        if areas:
            print(f"  {category}: {len(areas)} localities in {city}")
            raw = search_by_locality(source, cache, city, category, areas,
                                     refresh, per_area, cap)
            print(f"  {category}: {len(raw)} businesses")
        else:
            cached = None if refresh else cache.get(source.name, city, category)
            if cached is not None:
                print(f"  {category}: {len(cached)} from cache (--refresh to re-scrape)")
                raw = cached
            else:
                print(f"  {category}: searching Google Maps...")
                raw = source.search(city, category, cap)
                cache.put(source.name, city, category, raw)
                print(f"  {category}: {len(raw)} found")

        # A locality search that runs thin gets widened by Google into the
        # next city along, so "Salons & Spas in <locality>, Tezpur" hands
        # back Guwahati businesses. Drop them before they reach the database
        # - they cost a website check and a row on a call sheet you'd have
        # to drive 200km to work.
        strays = 0
        unreachable = 0
        for item in raw:
            address = item.get("address") or ""
            elsewhere = address_elsewhere(address, city, known_cities)
            if elsewhere:
                strays += 1
                continue
            # Two ways to reach a business, and it only has to have one.
            # A phone number is the good one. Failing that, an Instagram
            # profile - which is what a salon or makeup studio with no
            # number on its listing has almost always put in the website
            # slot instead, because that account is where it takes bookings
            # and a DM lands with the owner. With neither, drop it here
            # rather than at workbook time: it isn't worth a website fetch,
            # a row in the database or a line on SKIPPED. Rows stored before
            # this check still get sorted by filter_and_dedupe.
            phone = format_phone(item.get("phone"))
            instagram = (instagram_handle(item.get("instagram"))
                         or instagram_handle(item.get("website")))
            if skip_no_phone and not normalize_phone(phone) and not instagram:
                unreachable += 1
                continue
            hours = clean_hours(item.get("hours"))
            rows.append({
                "place_id": item.get("place_id"),
                "city": city,
                "category": category,
                "name": item.get("name") or "",
                "phone": phone,
                "instagram": instagram,
                "website": item.get("website") or "",
                "web_status": "",
                "web_issues": "",
                "rating": item.get("rating"),
                "reviews": item.get("reviews"),
                # The address is more precise when it parses; the locality we
                # searched is the fallback when it doesn't.
                "area": (area_from_address(address, city, known_cities)
                         or item.get("source_area", "")),
                "address": address,
                "hours": hours,
                "call_window": best_call_window(hours),
                "maps_link": item.get("maps_link") or "",
                "chain": "Yes" if is_chain(item.get("name") or "", chains) else "No",
                "closed": 1 if item.get("closed") else 0,
            })
        if strays:
            print(f"  {category}: {strays} listing(s) outside {city} ignored")
        if unreachable:
            print(f"  {category}: {unreachable} listing(s) with no phone number "
                  f"and no Instagram ignored")
    return rows


def workbook_path(city: str) -> str:
    return os.path.join(OUTPUT, f"{slugify(city)}.xlsx")


def previous_workbook(city: str) -> str:
    """The file to read your edits out of.

    Workbooks used to be named Leads_<City>.xlsx. If one is still sitting
    there and the new file doesn't exist yet, that's where a fortnight of
    call notes lives, so read from it once and let this run carry them over.
    """
    path = workbook_path(city)
    if os.path.exists(path):
        return path
    legacy = os.path.join(OUTPUT, f"Leads_{slugify(city)}.xlsx")
    if os.path.exists(legacy):
        print(f"  carrying your notes over from {os.path.basename(legacy)}")
        return legacy
    return path


def rebuild(config: dict, city: str, store: Store) -> tuple[int, int]:
    """Merge your edits over the stored data and rewrite the workbook."""
    path = workbook_path(city)
    os.makedirs(OUTPUT, exist_ok=True)

    if is_locked(path):
        raise SystemExit(
            f"\n{os.path.basename(path)} is open in Excel. Close it and run this again "
            "- I won't write over a file you're editing."
        )

    # Your columns come out first, so nothing below this line can lose them.
    source_file = previous_workbook(city)
    edits = read_user_edits(source_file)
    statuses, outcomes = read_custom_lists(source_file)

    donotcall = GlobalList(os.path.join(DATA, "donotcall.csv"))
    clients = GlobalList(os.path.join(DATA, "clients.csv"))

    message = config["agency"]["whatsapp_message"]
    merged: list[dict] = []
    for row in store.load_city(city):
        mine = edits.get(row["lead_id"], {})
        lead = {**row, **mine, "_has_edits": bool(mine)}
        # An empty status would leave the lead out of every dashboard count
        # and out of the follow-up formula, so a fresh lead starts at "New".
        lead["status"] = lead.get("status") or DEFAULT_STATUS
        lead["whatsapp_url"] = whatsapp_url(
            lead.get("phone"),
            message.format(name=lead.get("name", "there"), city=city),
        )
        lead["last_updated"] = _as_date(lead.get("last_updated"))
        merged.append(lead)

    # Your decisions become permanent, across every city you ever run.
    for lead in merged:
        if lead.get("status") == "Do Not Call":
            donotcall.add(lead, "marked in the workbook")
        elif lead.get("status") == "WON":
            clients.add(lead, "won")
    donotcall.save()
    clients.save()

    keep, skipped = filter_and_dedupe(
        merged, donotcall, clients,
        skip_no_phone=config["filters"].get("skip_no_phone", True),
        skip_chains=config["filters"].get("skip_chains", True),
        city=city,
        known_cities=config.get("cities") or [],
    )

    saved = snapshot(path, BACKUPS)
    # Config order decides the tab order, so the sheets read the way you think
    # about the work rather than alphabetically.
    write_workbook(path, city, keep, skipped,
                   config.get("categories") or [],
                   pitches=config.get("pitches") or {},
                   statuses=statuses, outcomes=outcomes)

    if saved:
        print(f"  previous copy kept at backups/{os.path.basename(saved)}")
    print(f"\n  -> {path}")
    return len(keep), len(skipped)


def _as_date(value):
    if isinstance(value, str) and value:
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a call sheet for one city.")
    parser.add_argument("--city", required=True)
    parser.add_argument("--category", action="append", default=[],
                        help="repeatable; omit with --all-categories")
    parser.add_argument("--all-categories", action="store_true",
                        help="every category listed in config.yaml")
    parser.add_argument("--rebuild-only", action="store_true",
                        help="no scraping - just merge your edits and rewrite the file")
    parser.add_argument("--refresh", action="store_true",
                        help="ignore the cache and re-scrape")
    parser.add_argument("--limit", type=int,
                        help="businesses per category this run; overrides config")
    parser.add_argument("--no-website-check", action="store_true")
    parser.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    args = parser.parse_args()

    config = load_config(args.config)
    city = args.city.strip()

    categories = config["categories"] if args.all_categories else args.category
    if not categories and not args.rebuild_only:
        parser.error("give --category, or --all-categories, or --rebuild-only")

    store = Store(os.path.join(DATA, "leads.db"))
    try:
        print(f"\n{city}")
        if not args.rebuild_only:
            rows = collect(config, city, categories, args.refresh, args.limit)

            check = config["website_check"].get("enabled", True) and not args.no_website_check
            if check and rows:
                print(f"\n  checking {len(rows)} websites...")
                web.enrich_all(rows, config["website_check"].get("workers", 8))
                weak = sum(1 for r in rows if r["web_status"] != "Real Site")
                print(f"  {weak} of {len(rows)} have no real website - those are your leads")

            new, updated = store.upsert_many(rows)
            print(f"\n  {new} new, {updated} refreshed")

        print("\n  building workbook...")
        kept, skipped = rebuild(config, city, store)
        print(f"  {kept} on the call list, {skipped} on SKIPPED\n")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
