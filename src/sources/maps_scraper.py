"""Google Maps scraper.

Be aware of what this is: Google's markup is not a public interface, and it
changes without warning. Selectors here are ordered most-stable-first and
every extraction degrades to "" rather than crashing, so a layout change
costs you a blank column rather than a failed run. If several fields go
blank at once, that's the signal to switch to sources/places_api.py.

It is also deliberately unhurried. Requests are paced, one browser is
reused, and results are cached - partly to avoid getting blocked, partly
because there is no reason to be rude about it.
"""

from __future__ import annotations

import random
import re
import time

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from ..util import instagram_handle

# The stable-ish hook: every Maps place URL embeds a hex pair that uniquely
# identifies the business. Preferred over hashing the name, which changes.
PLACE_KEY = re.compile(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", re.I)
REVIEW_COUNT = re.compile(r"([\d,]+)")

FEED = 'div[role="feed"]'
RESULT_LINKS = [
    'div[role="feed"] a[href*="/maps/place/"]',
    'a.hfpxzc',
]

# Gathering links is cheap - it's opening each listing that costs time - so
# scroll a fair way past the number wanted and let the duplicate filter
# decide. Capped so a dense locality can't turn into an endless scroll.
LINK_OVERSHOOT = 3
MAX_LINKS = 120


class MapsScraper:
    name = "gmaps"

    def __init__(self, headless: bool = True, pace: float = 1.2, locale: str = "en-IN"):
        self.headless = headless
        self.pace = pace
        self.locale = locale

    # -- public -----------------------------------------------------------
    def search(self, city: str, category: str, limit: int = 60,
               areas: list[str] | None = None, per_area: int | None = None,
               skip_ids: set[str] | None = None, on_area=None) -> list[dict]:
        """Scrape a category, either city-wide or locality by locality.

        A single city-wide Maps search stops showing you results long before
        it has run out of businesses - which is why asking for "Dental
        Clinics in Shillong" returns a couple of dozen when there are far
        more. Searching each locality in turn gets past that, at the cost of
        a lot of overlap, which `seen` throws away for free.
        """
        queries = ([(area, f"{category} in {area}, {city}") for area in areas]
                   if areas else [("", f"{category} in {city}")])
        per_area = per_area or limit
        seen = set(skip_ids or ())
        rows: list[dict] = []

        with sync_playwright() as pw:
            # channel="chromium" runs the full browser rather than the
            # stripped headless shell. Maps behaves noticeably better with
            # it, and it means only one browser needs installing. One browser
            # serves every locality - relaunching it per search would cost
            # more than the searches do.
            browser = self._launch(pw)
            context = browser.new_context(
                locale=self.locale,
                viewport={"width": 1360, "height": 900},
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/125.0.0.0 Safari/537.36"),
            )
            page = context.new_page()
            try:
                for area, query in queries:
                    if len(rows) >= limit:
                        print(f"    stopping at {limit} - raise max_per_category to go deeper")
                        break
                    found = self._one_search(
                        page, query, city, category, area,
                        min(per_area, limit - len(rows)), seen)
                    rows.extend(found)
                    if area:
                        print(f"    {area}: {len(found)} new  ({len(rows)} so far)")
                    if on_area:
                        on_area(area, found)
            finally:
                context.close()
                browser.close()
        return rows

    def _one_search(self, page, query: str, city: str, category: str, area: str,
                    limit: int, seen: set[str]) -> list[dict]:
        """One Maps query. Appends to `seen` so later queries skip what it found."""
        # Collect more links than we need: neighbouring localities overlap
        # heavily, so a good share of what comes back is already in `seen`.
        links = self._collect_links(page, query, min(limit * LINK_OVERSHOOT, MAX_LINKS))
        rows: list[dict] = []
        opened = 0
        if not area:
            print(f"    found {len(links)} listings, opening each for details")

        for href in links:
            if len(rows) >= limit:
                break
            # The place id is in the link, so a business another locality
            # already turned up costs nothing here - no page load at all.
            key = self._place_key(href)
            if key and key in seen:
                continue

            detail = self._open_place(page, href)
            opened += 1
            if detail and detail["place_id"] not in seen:
                seen.add(detail["place_id"])
                detail["city"] = city
                detail["category"] = category
                detail["source_area"] = area
                rows.append(detail)
            if not area and (opened % 10 == 0):
                print(f"    {opened} opened, {len(rows)} kept")
            self._wait()
        return rows

    def _place_key(self, href: str) -> str:
        match = PLACE_KEY.search(href or "")
        return match.group(1) if match else ""

    # -- internals --------------------------------------------------------
    def _launch(self, pw):
        try:
            return pw.chromium.launch(headless=self.headless, channel="chromium")
        except Exception:
            # Older Playwright installs won't know the channel; the bundled
            # headless shell is a fine fallback.
            return pw.chromium.launch(headless=self.headless)

    def _wait(self) -> None:
        time.sleep(self.pace + random.uniform(0, 0.6))

    def _consent(self, page) -> None:
        """Google's cookie wall, which varies by region and A/B bucket."""
        for selector in ('button[aria-label*="Accept all"]',
                         'button[aria-label*="Reject all"]',
                         'form[action*="consent"] button',
                         'button:has-text("Accept all")',
                         'button:has-text("Reject all")'):
            try:
                button = page.locator(selector).first
                if button.is_visible(timeout=1200):
                    button.click(timeout=2500)
                    page.wait_for_timeout(1200)
                    return
            except Exception:
                continue

    def _collect_links(self, page, query: str, limit: int) -> list[str]:
        page.goto(f"https://www.google.com/maps/search/{query.replace(' ', '+')}/?hl=en",
                  wait_until="domcontentloaded", timeout=45_000)
        self._consent(page)

        try:
            page.wait_for_selector(FEED, timeout=25_000)
        except PWTimeout:
            # A single strong match sometimes skips the list and opens the
            # place directly - that's still one usable lead.
            if "/maps/place/" in page.url:
                return [page.url]
            print("    no results feed appeared (Google may have changed its layout)")
            return []

        seen: list[str] = []
        stale = 0
        while len(seen) < limit and stale < 4:
            before = len(seen)
            for selector in RESULT_LINKS:
                for el in page.locator(selector).all():
                    try:
                        href = el.get_attribute("href")
                    except Exception:
                        continue
                    if href and "/maps/place/" in href and href not in seen:
                        seen.append(href)
                if seen:
                    break

            # Scroll the results pane itself, not the window.
            try:
                page.locator(FEED).hover(timeout=3000)
                page.mouse.wheel(0, 3000)
            except Exception:
                pass
            page.wait_for_timeout(1400)

            if page.locator('text="You\'ve reached the end of the list."').count():
                break
            stale = stale + 1 if len(seen) == before else 0
        return seen

    def _open_place(self, page, href: str) -> dict | None:
        try:
            page.goto(href, wait_until="domcontentloaded", timeout=35_000)
            page.wait_for_selector("h1", timeout=12_000)
        except Exception:
            return None

        name = self._text(page, "h1")
        if not name:
            return None

        key = PLACE_KEY.search(page.url) or PLACE_KEY.search(href)
        place_id = key.group(1) if key else f"name:{name}|{self._address(page)}"

        body = self._body_text(page)
        return {
            "place_id": place_id,
            "name": name,
            "phone": self._phone(page),
            "website": self._website(page),
            "instagram": self._instagram(page),
            "rating": self._rating(page),
            "reviews": self._reviews(page),
            "address": self._address(page),
            "hours": self._hours(page),
            "maps_link": page.url,
            "closed": ("permanently closed" in body or "temporarily closed" in body),
        }

    # -- field extraction, each one failure-tolerant ------------------------
    def _text(self, page, selector: str) -> str:
        try:
            el = page.locator(selector).first
            return (el.inner_text(timeout=3500) or "").strip()
        except Exception:
            return ""

    def _attr(self, page, selector: str, attribute: str) -> str:
        try:
            el = page.locator(selector).first
            return (el.get_attribute(attribute, timeout=3500) or "").strip()
        except Exception:
            return ""

    def _body_text(self, page) -> str:
        try:
            return (page.locator("body").inner_text(timeout=4000) or "").lower()
        except Exception:
            return ""

    def _phone(self, page) -> str:
        # data-item-id carries the number in a machine-readable form, which
        # survives visual redesigns better than scraping the label.
        raw = self._attr(page, 'button[data-item-id^="phone:tel:"]', "data-item-id")
        if raw:
            return raw.split("phone:tel:")[-1]
        label = self._attr(page, 'button[aria-label*="Phone:"]', "aria-label")
        return label.split("Phone:")[-1].strip() if label else ""

    def _website(self, page) -> str:
        href = self._attr(page, 'a[data-item-id="authority"]', "href")
        if href:
            return href
        return self._attr(page, 'a[aria-label^="Website:"]', "href")

    def _instagram(self, page) -> str:
        """The listing's Instagram profile, if it links to one.

        A business with no phone number is usually not a dead end - it has
        put its Instagram in the website slot, because that account is how
        it takes bookings. That's the common case and it costs nothing, so
        the authority link is checked first. Failing that, any anchor on the
        panel pointing at Instagram will do; Maps occasionally renders a
        second one under the profile.
        """
        for candidate in (self._attr(page, 'a[data-item-id="authority"]', "href"),
                          self._attr(page, 'a[href*="instagram.com"]', "href")):
            handle = instagram_handle(candidate)
            if handle:
                return handle
        return ""

    def _address(self, page) -> str:
        label = self._attr(page, 'button[data-item-id="address"]', "aria-label")
        if label:
            return label.split("Address:")[-1].strip()
        return self._text(page, 'button[data-item-id="address"]')

    def _hours(self, page) -> str:
        for selector in ('button[data-item-id="oh"]',
                         'div[aria-label*="Hours"]',
                         '[jsaction*="openhours"]'):
            label = self._attr(page, selector, "aria-label") or self._text(page, selector)
            if label:
                return re.sub(r"\s+", " ", label).strip()[:180]
        return ""

    def _rating(self, page):
        text = self._text(page, 'div.F7nice') or self._attr(
            page, 'div[role="img"][aria-label*="star"]', "aria-label")
        match = re.search(r"(\d\.\d)", text or "")
        return float(match.group(1)) if match else None

    def _reviews(self, page):
        text = self._text(page, 'div.F7nice')
        match = re.search(r"\(([\d,]+)\)", text or "")
        if not match:
            label = self._attr(page, 'button[aria-label*="review"]', "aria-label")
            match = REVIEW_COUNT.search(label or "")
        if not match:
            return None
        try:
            return int(match.group(1).replace(",", ""))
        except ValueError:
            return None
