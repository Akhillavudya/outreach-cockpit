"""Small shared helpers: phone and Instagram handling, chain detection,
call windows."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import quote

# India-first, because that's who you're calling. Anything that doesn't
# reduce to a 10-digit mobile/landline is kept as-is and flagged.
_DIGITS = re.compile(r"\D+")


def normalize_phone(raw: str | None) -> str:
    """Reduce any format to bare 10 digits, or '' if it isn't usable.

    This is the dedupe key: two Maps listings sharing a number are one
    business, and calling the same owner twice looks disorganised.
    """
    if not raw:
        return ""
    d = _DIGITS.sub("", str(raw))
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if len(d) == 10 else ""


def format_phone(raw: str | None) -> str:
    n = normalize_phone(raw)
    if not n:
        return (raw or "").strip()
    return f"+91 {n[:5]} {n[5:]}"


def whatsapp_url(raw: str | None, message: str) -> str:
    """Pre-typed WhatsApp message - one click from the sheet to a sent pitch."""
    n = normalize_phone(raw)
    if not n:
        return ""
    return f"https://wa.me/91{n}?text={quote(message)}"


# Instagram is the second way in. A salon or makeup studio with no phone on
# its Maps listing has very often put its Instagram profile in the website
# slot instead - that account *is* their shopfront, and a DM reaches the
# owner directly.
#
# Only the first path segment counts, so a link to a post or a hashtag page
# ("/p/CxYz123/", "/explore/tags/salon/") yields nothing rather than a
# handle nobody can message. Everything after it is tracking junk Instagram
# staples onto shared links (?igshid=, ?utm_source=qr) - two listings for
# one shop rarely carry the same junk, so it goes before anything compares
# two handles.
_INSTAGRAM = re.compile(r"(?:instagram\.com|instagr\.am)/@?([A-Za-z0-9._]+)", re.I)
_BARE_HANDLE = re.compile(r"^[A-Za-z0-9._]{2,30}$")

# Instagram's own paths, not a business account.
_NOT_A_HANDLE = {"p", "reel", "reels", "explore", "accounts", "stories",
                 "direct", "about", "developer", "legal", "privacy", "tv",
                 "instagram"}


def instagram_handle(raw: str | None) -> str:
    """Bare lowercase handle from a profile URL, an @mention or a handle.

    '' for anything else, including a link to a post rather than a profile.
    """
    if not raw:
        return ""
    text = str(raw).strip()
    if "instagram.com" in text.lower() or "instagr.am" in text.lower():
        match = _INSTAGRAM.search(text)
        handle = match.group(1) if match else ""
    else:
        handle = text.lstrip("@")
        handle = handle if _BARE_HANDLE.match(handle) else ""
    handle = handle.strip("._").lower()
    if not handle or handle in _NOT_A_HANDLE or len(handle) > 30:
        return ""
    # A handle is never all digits - that's a stray path segment or a phone
    # number that lost its formatting, not an account.
    return handle if any(c.isalpha() for c in handle) else ""


def instagram_url(handle: str | None) -> str:
    h = instagram_handle(handle)
    return f"https://www.instagram.com/{h}/" if h else ""


def lead_id_for(place_id: str) -> str:
    """Stable short id derived from the Maps place id.

    This is the merge key between your notes and freshly scraped data, so it
    must never change for a given business.
    """
    return hashlib.sha1(place_id.encode("utf-8")).hexdigest()[:8]


def is_chain(name: str, chain_names: list[str]) -> bool:
    low = (name or "").lower()
    return any(c.lower() in low for c in chain_names)


_TIME = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)

# Maps renders its clock and chevron glyphs from an icon font, which arrive
# as private-use codepoints and show up in Excel as empty boxes.
_ICON_FONT = re.compile(r"[-\U000f0000-\U000ffffd]")
_LIVE_STATUS = re.compile(r"^(open now|open|closed|closes soon|opens soon)\s*[·⋅\-–|]\s*", re.I)


def clean_hours(raw: str | None) -> str:
    """Tidy the hours blob Maps gives us.

    The leading "Open"/"Closed" is the shop's state at the moment of
    scraping, which is meaningless by the time you read the sheet - and
    reads alarmingly like the business has shut down. The useful half is
    what follows it.
    """
    if not raw:
        return ""
    text = _ICON_FONT.sub("", str(raw))
    text = re.sub(r"\s+", " ", text).strip(" ·⋅|-–\t")
    text = _LIVE_STATUS.sub("", text)
    # Maps tacks on provenance like "Updated by this business" - noise here.
    text = re.split(r"\bUpdated\b|\bHide open hours\b|\bSuggest new hours\b", text)[0]
    return text.strip(" ·⋅|-–,")


def best_call_window(hours: str | None) -> str:
    """Roughly an hour after they open, for two hours.

    Calling a salon at 9am when it opens at 11 wastes the lead - you get a
    voicemail and the number goes cold in your head. Where the opening time
    isn't knowable this returns nothing, because a confidently wrong window
    would have you ringing people after closing time.
    """
    if not hours:
        return ""
    low = hours.lower()
    if "24 hours" in low:
        return "10:00-12:00"
    if "closes" in low and "opens" not in low:
        return ""  # tells us when they shut, not when they start
    m = _TIME.search(hours)
    if not m:
        return ""
    hour = int(m.group(1))
    ampm = (m.group(3) or "").lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if not 0 <= hour <= 23:
        return ""
    start = min(hour + 1, 20)
    end = min(start + 2, 21)
    return f"{start:02d}:00-{end:02d}:00"


STATES = (
    "meghalaya|assam|tripura|manipur|nagaland|mizoram|arunachal pradesh|sikkim|"
    "west bengal|bihar|jharkhand|odisha|delhi|maharashtra|karnataka|kerala|"
    "tamil nadu|telangana|andhra pradesh|gujarat|rajasthan|punjab|haryana|"
    "uttar pradesh|madhya pradesh|india"
)
_STATE = re.compile(STATES, re.I)
_PINCODE = re.compile(r"\b\d{6}\b")


def area_from_address(address: str | None, city: str,
                      other_cities: list[str] | None = None) -> str:
    """The locality, which is how you'll actually plan a day of calls.

    Indian Maps addresses run specific-to-general - "2nd Floor, GS Road,
    Police Bazar, Shillong, Meghalaya 793001" - so once the city, state and
    pincode are stripped, the last surviving part is the neighbourhood.

    `other_cities` are the names that must never survive as an "area". A
    Tezpur search that picks up a Guwahati listing used to label it Area
    "Guwahati", which reads as a locality of Tezpur and sends you driving
    the wrong way. Such rows are dropped upstream now; this is the backstop
    for the ones whose address has no state or pincode to catch them by.
    """
    if not address:
        return ""
    others = [c.lower() for c in (other_cities or []) if c and c.lower() != city.lower()]
    parts = [p.strip() for p in address.split(",") if p.strip()]
    parts = [p for p in parts
             if city.lower() not in p.lower()
             and not any(o in p.lower() for o in others)
             and not _STATE.search(p)
             and not _PINCODE.search(p)
             and not re.fullmatch(r"[\d\s\-+()]+", p)]
    return parts[-1] if parts else ""


def city_from_address(address: str | None) -> str:
    """The city an address actually names, or '' when it can't be told.

    Same specific-to-general ordering: the city is whatever sits immediately
    before the state / pincode tail. Anchor on the *last* such part, because
    a stray pincode dropped mid-address ("Behind, 781021, Barnachal Path,
    Bamunimaidan, Guwahati, Assam 781021") would otherwise cut the address
    off far too early.
    """
    if not address:
        return ""
    parts = [p.strip() for p in str(address).split(",") if p.strip()]
    anchors = [i for i, p in enumerate(parts)
               if _STATE.search(p) or _PINCODE.search(p)]
    if not anchors or anchors[-1] == 0:
        return ""
    return parts[anchors[-1] - 1]


def address_elsewhere(address: str | None, city: str,
                      known_cities: list[str] | None = None) -> str:
    """Name the *other* city this address belongs to, or '' if it's fine.

    Google widens a search when a locality runs thin, so "Salons & Spas in
    <locality>, Tezpur" happily returns Guwahati businesses two hundred
    kilometres away. They are not leads for a Tezpur call day.

    Deliberately conservative: it only objects when the address names a city
    you actually work, so genuine outskirts and villages ("Mawiong",
    "Parmai Gauli Gaon", "Dhekiajuli") stay on the list rather than being
    quietly binned for not being spelled like the city.
    """
    found = city_from_address(address)
    if not found:
        return ""
    low = found.lower()
    if city.lower() in low or low in city.lower():
        return ""
    for other in known_cities or []:
        if other and other.lower() != city.lower() and other.lower() in low:
            return other
    return ""


# Words that describe what the business *is*, not which business it is.
# Stripping them is what lets "Medusa" and "Medusa A Unisex Salon" - one
# shop, two Maps listings, two different phone numbers - collapse into one
# row instead of both landing on your call list.
_GENERIC = {
    "a", "an", "the", "and", "&", "by",
    "salon", "salons", "saloon", "saloons", "parlour", "parlor", "parlours",
    "spa", "spas", "studio", "studios", "academy", "unisex", "beauty",
    "hair", "family", "ladies", "gents", "mens", "womens", "professional",
    "centre", "center", "care", "lounge", "boutique",
}
_WORD = re.compile(r"[a-z0-9]+")


def name_key(name: str | None) -> str:
    """Identity of a business name, for spotting one shop listed twice.

    Falls back to the plain normalised name whenever stripping the generic
    words leaves too little to be sure - "The Hair Studio" must not become
    an empty key that swallows every other salon in town.
    """
    words = _WORD.findall((name or "").lower())
    if not words:
        return ""
    core = [w for w in words if w not in _GENERIC]
    joined = "".join(core)
    return joined if len(joined) >= 4 else "".join(words)


def slugify(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip()).strip("_")
