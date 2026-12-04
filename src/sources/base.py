"""The seam between "where leads come from" and everything else.

Today that's a Maps scraper. When you're ready to put a card on a Google
Cloud account, places_api.py implements this same three-method shape and
one line of config swaps it in - nothing downstream changes, and the leads
you've already collected keep their identity because both sources key on
the same place_id.
"""

from __future__ import annotations

import json
import os
import time
from typing import Protocol


class LeadSource(Protocol):
    name: str

    def search(self, city: str, category: str, limit: int,
               areas: list[str] | None = None, per_area: int | None = None,
               skip_ids: set[str] | None = None, on_area=None) -> list[dict]:
        """Return raw lead dicts.

        Each dict should carry at least:
            place_id, name, phone, instagram, website, rating, reviews,
            address, hours, maps_link, closed
        Missing values should be "" or None rather than absent, so the store
        can tell "we looked and there wasn't one" from "we never asked".

        `areas` are localities inside the city to search one at a time -
        "Dental Clinics in Police Bazar, Shillong" rather than one city-wide
        query, because Maps caps a single search long before it has shown you
        everything in the city. `per_area` caps each of those searches and
        `limit` caps the lot. `skip_ids` are place ids already collected, so
        the heavy overlap between neighbouring localities costs nothing.
        `on_area(area, rows)` is called as each locality finishes, which is
        what lets a run that dies halfway keep what it already found.
        """
        ...


class Cache:
    """Disk cache of raw source results.

    Re-running a city to pick up your edits shouldn't mean hammering Google
    again - and once you move to the paid API, it shouldn't mean paying
    twice for the same answer either.
    """

    def __init__(self, directory: str, max_age_days: int = 7):
        self.dir = directory
        self.max_age = max_age_days * 86400
        os.makedirs(directory, exist_ok=True)

    def _path(self, source: str, city: str, category: str, area: str = "") -> str:
        # One file per locality, so an interrupted run only loses the
        # locality it was in the middle of.
        parts = f"{source}_{city}_{category}" + (f"_{area}" if area else "")
        safe = "".join(c if c.isalnum() else "_" for c in parts)
        return os.path.join(self.dir, f"{safe}.json")

    def get(self, source: str, city: str, category: str,
            area: str = "") -> list[dict] | None:
        path = self._path(source, city, category, area)
        if not os.path.exists(path):
            return None
        if time.time() - os.path.getmtime(path) > self.max_age:
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, source: str, city: str, category: str, rows: list[dict],
            area: str = "") -> None:
        try:
            with open(self._path(source, city, category, area), "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False, indent=1)
        except OSError:
            pass  # a cache miss next time is not worth failing a run over
