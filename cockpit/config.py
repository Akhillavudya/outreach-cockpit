"""Paths, knobs, and the one field mapping everything else reads from.

The mapping exists because the cockpit talks about leads in its own words
(`business_name`, `review_count`) while the database uses the lead
generator's (`name`, `reviews`). One dict here means a column rename in
src/store.py is a one-line fix rather than a hunt through the module.
"""

from __future__ import annotations

import datetime as dt
import os

try:
    from dotenv import load_dotenv
except ImportError:  # dotenv is a convenience, not a requirement
    def load_dotenv(*_a, **_k) -> bool:
        return False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CONFIG_YAML = os.path.join(ROOT, "config.yaml")

# The three files that hold real outreach history, each overridable by an
# environment variable.
#
# The defaults are the only ones you should ever run with. The overrides exist
# so the send loop can be exercised end to end - marked sent, outcome pressed,
# do-not-call appended - against a copy, without writing a record of a message
# that was never sent. `run.py` knows nothing about these; point the cockpit
# somewhere else and the lead generator still reads and writes data/leads.db.
DEFAULT_DB = os.path.join(DATA, "leads.db")
DB_PATH = os.getenv("COCKPIT_DB") or DEFAULT_DB
DONOTCALL_CSV = os.getenv("COCKPIT_DONOTCALL") or os.path.join(DATA, "donotcall.csv")
CLIENTS_CSV = os.getenv("COCKPIT_CLIENTS") or os.path.join(DATA, "clients.csv")


def is_sandbox() -> bool:
    """True when pointed at anything but the real database. Reported by
    /api/meta and shown as a banner, because a page that looks identical
    whether or not it is writing real history is a page that will eventually
    be mistaken for the other one."""
    return os.path.abspath(DB_PATH) != os.path.abspath(DEFAULT_DB)
OUTPUT = os.path.join(ROOT, "output")      # where run.py writes workbooks
RUNS_DIR = os.path.join(DATA, "runs")      # raw stdout, one file per run
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

load_dotenv(os.path.join(ROOT, ".env"))


# --------------------------------------------------------------------------
# Field mapping: cockpit name -> real column in the `leads` table
#
# Verified against the live database on 2026-08-06. `owner_name` is
# deliberately absent: it is a column you type into the workbook, held in
# src/excel/layout.py and read back at merge time, and it is never persisted
# to SQLite. There is nothing to map it to, so messages personalise off the
# fields below instead - `area` in particular, which has no blanks at all.
# --------------------------------------------------------------------------

LEADS_TABLE = "leads"

FIELDS = {
    "place_id": "place_id",       # TEXT UNIQUE - the FK the new tables key on
    "lead_id": "lead_id",         # PK; also the key donotcall/clients.csv use
    "business_name": "name",
    "phone_display": "phone",     # "+91 98000 00000" - for reading aloud
    "phone_digits": "phone_norm",  # bare 10 digits - what the deep link needs
    "web_status": "web_status",
    "web_issues": "web_issues",
    "area": "area",
    "city": "city",
    "category": "category",
    "rating": "rating",
    "review_count": "reviews",    # note: column is `reviews`, not `review_count`
    "website": "website",
    "chain": "chain",
    "closed": "closed",
    "maps_link": "maps_link",
    # Read by the detail drawer only. `call_window` is the lead generator's
    # own judgement of when this business will pick up, and `last_updated`
    # is how you tell a fresh grade from a five-day-old one.
    "address": "address",
    "hours": "hours",
    "call_window": "call_window",
    "first_seen": "first_seen",
    "last_updated": "last_updated",
}

# Fields the message generator is allowed to see. Kept explicit so a future
# column can't leak into a prompt without someone deciding it should.
PERSONALISING_FIELDS = [
    "business_name", "area", "city", "category",
    "web_status", "web_issues", "rating", "review_count",
]


# --------------------------------------------------------------------------
# Deep links
# --------------------------------------------------------------------------

# web opens web.whatsapp.com in another tab of the same browser, so the
# account that answers is the one already linked there - WhatsApp Business if
# that is what you scanned in. whatsapp:// hands off to WhatsApp Desktop
# instead, and wa.me goes through a redirect that lands on either. Which one
# actually pre-fills the message box differs by machine, so all three are
# built and this picks the default.
LINK_SCHEME = os.getenv("COCKPIT_LINK_SCHEME", "web")  # web | whatsapp | wa.me

COUNTRY_CODE = "91"


# --------------------------------------------------------------------------
# Gemini
# --------------------------------------------------------------------------

# An alias rather than a pinned version, because Google retires dated model
# ids on a schedule and a hard-coded one turns into a 404 months later.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

# Checked at call time, never at import, so `inspect_db` and `migrate` run
# fine on a machine with no key.
GEMINI_KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def gemini_api_key() -> str | None:
    for var in GEMINI_KEY_VARS:
        value = os.getenv(var)
        if value and value.strip():
            return value.strip()
    return None


# --------------------------------------------------------------------------
# config.yaml
#
# The same file run.py reads. The cockpit reads it for two reasons: the city
# and category dropdowns must offer exactly what the CLI will accept, and an
# optional `cockpit:` block holds the pacing knobs.
#
# Read here, never written. One module writes it - cockpit/places.py, for the
# `cities:` and `localities:` blocks the Generate page edits - and it splices
# lines rather than rewriting the file, so the rest stays yours to edit by
# hand. Nothing else in the cockpit writes config.yaml, and nothing at all
# writes the other blocks.
# --------------------------------------------------------------------------

# What the pacing knobs mean, and why these numbers:
#   dial_target      dials a day aims at when you haven't said otherwise
#   daily_cap        where the day's queue is capped to start with
#   ramp_step        how much the cap grows per healthy week
#   ramp_ceiling     hard stop; more than this a day stops being manual
#   health_window    how many recent sends the block+negative rate is judged over
#   health_days      how far back that window is allowed to reach
#   health_threshold above this rate, warn and stop ramping
#   ramp_gap_days    no sends for this long and the ramp starts over
#   followup_days    days after touch 1 for touch 2, then after touch 2 for 3
#   followup_grace   days an overdue follow-up waits before the lead goes cold
#   day_start_hour   when the outreach day rolls over (see work_day below)
#   message_language which language new drafts are written in by default
#   sender_name      the person who signs the message
#   agency_name      the studio's name, the second line of the sign-off
#   agency_site      the address on the third line, and what the link points at
#   agency_url       the same address with a scheme, for the UI to link
COCKPIT_DEFAULTS: dict = {
    # A target, not a cap: nothing enforces it and going over is a good
    # afternoon. Overridden per day from the header - see cockpit/calls.py.
    "dial_target": 40,
    "daily_cap": 25,
    "ramp_step": 5,
    "ramp_ceiling": 60,
    "health_window": 40,
    "health_days": 30,
    "health_threshold": 0.15,
    "ramp_gap_days": 14,
    "followup_days": [3, 5],
    "followup_grace": 7,
    "day_start_hour": 5,
    "link_scheme": LINK_SCHEME,
    "message_language": "hinglish",   # hinglish | english | hindi
    "sender_name": "Akhil",
    "agency_name": "Frontage",
    "agency_site": "byfrontage.com",
    "agency_url": "https://byfrontage.com",
}

_yaml_cache: tuple[float, dict] | None = None


def load_yaml(path: str | None = None) -> dict:
    """config.yaml, re-read whenever it changes on disk.

    Cached on mtime so editing the file takes effect without restarting the
    server, and so a page that asks for the city list four times doesn't
    parse the YAML four times. Editing it from the Generate page counts as
    editing it on disk, which is why that page needs no cache-busting of its
    own - see cockpit/places.py.

    `path` defaults at call time rather than in the signature, so a test that
    points CONFIG_YAML at a copy is actually pointing this at the copy.
    """
    global _yaml_cache
    path = path or CONFIG_YAML
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return {}
    if _yaml_cache and _yaml_cache[0] == stamp:
        return _yaml_cache[1]
    try:
        import yaml
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception:
        return {}
    _yaml_cache = (stamp, data)
    return data


def cities() -> list[str]:
    return [str(c) for c in (load_yaml().get("cities") or [])]


def categories() -> list[str]:
    return [str(c) for c in (load_yaml().get("categories") or [])]


def localities(city: str) -> list[str]:
    block = load_yaml().get("localities") or {}
    return [str(a) for a in (block.get(city) or [])]


def settings() -> dict:
    """Pacing knobs: defaults overlaid with the `cockpit:` block, if present."""
    merged = dict(COCKPIT_DEFAULTS)
    block = load_yaml().get("cockpit")
    if isinstance(block, dict):
        merged.update({k: v for k, v in block.items() if v is not None})
    return merged


# --------------------------------------------------------------------------
# The outreach day
#
# Not the calendar day. Outreach happens in the evening and regularly runs
# past midnight - the first three messages this database ever recorded are
# stamped 01:23 - and a day that rolls over at 00:00 cuts one sitting in
# half: the queue you built at 11pm becomes unreachable, everything you
# skipped comes back, and the daily cap silently resets to zero mid-session.
#
# So the day rolls over at `day_start_hour` instead. Anything before that
# belongs to the previous day, which is what a person means by "last night".
# Every module that asks what day it is asks here, so the queue, the cap, the
# dashboard and the send loop cannot disagree about which day a message
# landed in.
# --------------------------------------------------------------------------

def day_start_hour() -> int:
    """When one outreach day becomes the next. 0 restores calendar days."""
    try:
        hour = int(settings().get("day_start_hour", 5))
    except (TypeError, ValueError):
        return 5
    return hour if 0 <= hour <= 23 else 5


def work_day(now: dt.datetime | None = None) -> str:
    """The outreach day `now` falls in, as YYYY-MM-DD."""
    now = now or dt.datetime.now()
    if now.hour < day_start_hour():
        now -= dt.timedelta(days=1)
    return now.date().isoformat()


def day_shift_sql() -> str:
    """The same rule as a SQLite date modifier, for grouping `messages` by
    the day they were sent rather than the calendar date on the timestamp.

    Used as `date(created_at, day_shift_sql())`. Returns `'+0 hours'` when
    the day starts at midnight, so the modifier is always safe to include
    and the SQL never has to be built two different ways.
    """
    return f"-{day_start_hour()} hours"


def sender() -> dict:
    """Who the message is from, and how it signs off.

    Every generated message ends with the same three lines - the person, the
    studio, the address - appended in code rather than asked for in the
    prompt, because a sign-off the model sometimes forgets is a sign-off you
    eventually send without.

    The third line is the bare domain, not `agency_url`: WhatsApp makes a
    link of it either way, and a person typing their own sign-off does not
    type "https://". `url` is still handed to the UI, which needs something
    it can put in an href.
    """
    knobs = settings()
    site = str(knobs.get("agency_site") or COCKPIT_DEFAULTS["agency_site"])
    name = str(knobs.get("sender_name") or COCKPIT_DEFAULTS["sender_name"])
    brand = str(knobs.get("agency_name") or COCKPIT_DEFAULTS["agency_name"])
    return {
        "name": name,
        "brand": brand,
        "site": site,
        "url": str(knobs.get("agency_url") or f"https://{site}"),
        "signoff": "\n".join((name, brand, site)),
    }
