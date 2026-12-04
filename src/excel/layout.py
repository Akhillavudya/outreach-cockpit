"""Single source of truth for the workbook's shape.

Everything about *what the Excel file looks like* lives here: column order,
who owns each column, the dropdown values, and the formulas. The writer
renders this; the reader uses it to find your edits again on the next run.

Column order is deliberate. It follows the physical act of making a call:
name -> phone -> WhatsApp -> Instagram -> what their web presence looks
like -> the dropdown you fill in. Those sit in columns C-J so they're all on
screen at once. Reference data you only occasionally need is pushed out to
the right.

Instagram earns a place among them rather than a spot in the reference
block, because for a lead with no phone number it is not reference data -
it is the only way to reach them, and it has to be visible without
scrolling.

One workbook per city, one worksheet per category, and each worksheet split
into two sections: no website first, has a website second. The split is the
whole point of the file - section 1 is who you ring today.
"""

from dataclasses import dataclass

SHEET_DASH = "DASHBOARD"
SHEET_SKIP = "SKIPPED"
SHEET_LISTS = "LISTS"
SHEET_PITCH = "PITCH"

# Pre-split workbooks kept every lead on one sheet with this name. The reader
# still recognises it so an old file's notes carry across to the new layout.
SHEET_CALL = "CALL LIST"

# Sheets that never hold leads, so the reader knows not to look in them.
NON_DATA_SHEETS = {SHEET_DASH, SHEET_SKIP, SHEET_LISTS, SHEET_PITCH}

HEADER_ROW = 0
FIRST_DATA_ROW = 1  # zero-based; row 2 in Excel


# --------------------------------------------------------------------------
# Columns
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Column:
    key: str
    header: str
    width: float
    owner: str  # "script" = locked, "user" = you fill, "formula" = computed
    fmt: str = "text"  # drives the cell format picked in writer.py


COLUMNS: list[Column] = [
    # --- identity ---------------------------------------------------------
    Column("lead_id", "Lead ID", 12, "script", "id"),
    Column("priority", "★ Pri", 7, "formula", "int"),
    Column("name", "Business Name", 34, "script", "name"),
    Column("phone", "Phone", 17, "script", "phone"),
    Column("whatsapp", "WhatsApp", 11, "script", "link"),
    Column("instagram", "Instagram", 18, "script", "link"),
    Column("web_status", "Web Status", 13, "script", "text"),
    # --- the block you edit while on the phone -----------------------------
    Column("status", "STATUS", 16, "user", "text"),
    Column("next_followup", "Next Follow-up", 14, "user", "date"),
    Column("notes", "Notes", 40, "user", "wrap"),
    Column("attempts", "Try", 5, "user", "int"),
    Column("last_contact", "Last Contact", 13, "user", "date"),
    Column("outcome", "Outcome", 22, "user", "text"),
    Column("owner_name", "Owner Name", 18, "user", "text"),
    Column("quoted", "Quoted", 11, "user", "money"),
    # --- computed nudges ---------------------------------------------------
    Column("due", "Due?", 10, "formula", "text"),
    Column("days_since", "Days", 6, "formula", "int"),
    # --- reference data, scroll right --------------------------------------
    Column("rating", "Rating", 8, "script", "rating"),
    Column("reviews", "Reviews", 9, "script", "int"),
    Column("web_issues", "Web Issues", 30, "script", "text"),
    Column("website", "Website URL", 34, "script", "text"),
    Column("category", "Category", 20, "script", "text"),
    Column("area", "Area", 18, "script", "text"),
    Column("hours", "Opening Hours", 22, "script", "text"),
    Column("call_window", "Best Call Window", 16, "script", "text"),
    Column("maps_link", "Maps", 8, "script", "link"),
    Column("address", "Address", 44, "script", "text"),
    Column("chain", "Chain?", 8, "script", "text"),
    Column("last_updated", "Updated", 12, "script", "date"),
]

# Columns whose contents belong to you and must survive every re-run.
USER_KEYS = [c.key for c in COLUMNS if c.owner == "user"]

# Freeze below the section-1 header so Lead ID / Priority / Business Name stay
# pinned while you scroll right, and the column titles stay readable when you
# scroll down into section 2. Column D onward scrolls.
FREEZE_AT = (2, 3)


def index_of(key: str) -> int:
    for i, c in enumerate(COLUMNS):
        if c.key == key:
            return i
    raise KeyError(f"no such column: {key}")


def col_letter(key: str) -> str:
    """Excel letter for a column key, e.g. 'status' -> 'G'."""
    n = index_of(key)
    letters = ""
    while True:
        letters = chr(ord("A") + n % 26) + letters
        n = n // 26 - 1
        if n < 0:
            return letters


def header_map() -> dict[str, str]:
    """header text -> column key, used by the reader to find your edits."""
    return {c.header: c.key for c in COLUMNS}


# --------------------------------------------------------------------------
# Category sheets and the two sections inside them
# --------------------------------------------------------------------------

# Exactly four, as asked for. Wide enough to read as a real break in the
# sheet, narrow enough that section 2 is still one scroll away.
GAP_ROWS = 4

SECTION_ONE = "SECTION 1  ·  NO WEBSITE"
SECTION_TWO = "SECTION 2  ·  HAS A WEBSITE"

# Where a lead lands. "Social Only" sits in section 1 on purpose: a Facebook
# page someone else owns is not a website, and the pitch is the same one you
# make to a business with nothing at all.
NO_WEBSITE_STATUSES = {"None", "Social Only"}

# Excel forbids these in a sheet name, and caps the name at 31 characters.
BAD_SHEET_CHARS = set(r"[]:*?/\'")
SHEET_NAME_LIMIT = 31

# Leads Google gave us no category for still need somewhere to live.
UNCATEGORISED = "Uncategorised"


def has_website(lead: dict) -> bool:
    """True if this business has a site of its own worth calling a website.

    The graded bucket decides it when the website checker has run. When it
    hasn't, fall back on whether Google listed a URL at all - a wrong guess
    there only moves a row between two visible sections, never loses it.
    """
    status = (lead.get("web_status") or "").strip()
    if status:
        return status not in NO_WEBSITE_STATUSES
    return bool((lead.get("website") or "").strip())


def sheet_name_for(category: str, taken: set[str] | None = None) -> str:
    """A legal, unique worksheet name for a category.

    Excel silently corrupts a workbook containing an illegal or duplicated
    sheet name, so both are handled here rather than trusted to config.
    """
    name = "".join(" " if ch in BAD_SHEET_CHARS else ch for ch in (category or "")).strip()
    name = " ".join(name.split()) or UNCATEGORISED
    name = name[:SHEET_NAME_LIMIT]

    taken = taken if taken is not None else set()
    if name.lower() not in {t.lower() for t in taken}:
        return name
    # "Dental Clinics", "Dental Clinics 2", ... - only reachable when two
    # categories collide after truncation.
    for n in range(2, 100):
        suffix = f" {n}"
        candidate = name[:SHEET_NAME_LIMIT - len(suffix)] + suffix
        if candidate.lower() not in {t.lower() for t in taken}:
            return candidate
    raise ValueError(f"could not find a free sheet name for {category!r}")


def quote_sheet(name: str) -> str:
    """Sheet name as it must appear inside a formula reference."""
    return "'" + name.replace("'", "''") + "'"


# --------------------------------------------------------------------------
# Dropdown values
# --------------------------------------------------------------------------

# Ordered roughly as a lead travels through them. Every one of these is a
# real thing that happens on a call - "Gatekeeper" especially, because for
# clinics and salons the receptionist answers most of the time and that is
# a different situation from nobody picking up.
STATUSES = [
    "New",
    "No Answer",
    "Call Back",
    "Gatekeeper",
    "Wrong Number",
    "No Phone",
    "Interested",
    "Demo Sent",
    "Quote Sent",
    "Negotiating",
    "WON",
    "Not Interested",
    "Later (3mo)",
    "Do Not Call",
    "Closed Down",
    "Duplicate",
]

DEFAULT_STATUS = "New"

# Statuses that mean "stop working this lead".
CLOSED_STATUSES = {"WON", "Not Interested", "Do Not Call", "Closed Down", "Duplicate"}

# Picking one of these beats typing a sentence while someone is talking.
OUTCOMES = [
    "Too expensive",
    "Already has a developer",
    "Happy with current site",
    "Not now",
    "Owner unavailable",
    "Wants demo first",
    "Send details on WhatsApp",
    "Asked for price",
    "Rude / hostile",
    "Language barrier",
]

# Five buckets, not a yes/no. "Has a bad website" is an easier sell than
# "has no website" - they already believe in the idea and already paid once.
WEB_STATUSES = ["None", "Social Only", "Free Builder", "Dead Site", "Real Site"]

# Anything that is not a real, working site is a prospect.
WEAK_WEB = ["None", "Social Only", "Free Builder", "Dead Site"]

# Status -> days until the next attempt. Drives the auto-suggested date in H.
FOLLOWUP_DAYS = {
    "No Answer": 1,
    "Gatekeeper": 1,
    "Call Back": 2,
    "Interested": 2,
    "Negotiating": 2,
    "Demo Sent": 3,
    "Quote Sent": 4,
    "Later (3mo)": 90,
}


# --------------------------------------------------------------------------
# Formulas
#
# These live in the sheet rather than in Python on purpose: you can read
# them, and you can retune the priority weights without touching any code.
# --------------------------------------------------------------------------

def priority_formula(row: int) -> str:
    """Row is 1-based Excel row. Score 0-100, higher = call sooner.

    A 4.6-star salon with 180 reviews and only an Instagram page lands near
    90. A brand-new clinic with no reviews and a Wix site lands near 45.
    """
    f = col_letter("web_status")
    q = col_letter("rating")
    r = col_letter("reviews")
    d = col_letter("phone")
    ch = col_letter("chain")
    weak = ",".join(f'${f}{row}="{w}"' for w in WEAK_WEB)
    return (
        f"=ROUND("
        f"IF(OR({weak}),40,0)"
        f"+IF(${f}{row}=\"Social Only\",15,0)"
        f"+20*MIN(N(${r}{row})/100,1)"
        f"+IF(N(${q}{row})>=4,10,0)"
        f"+IF(${d}{row}<>\"\",10,0)"
        f"+IF(${ch}{row}<>\"Yes\",5,0)"
        f",0)"
    )


def followup_formula(row: int) -> str:
    """Suggest the next callback date from the status you just picked.

    Type a real date over it and yours sticks - this is only a default.
    """
    g = col_letter("status")
    k = col_letter("last_contact")
    base = f'IF(${k}{row}="",TODAY(),${k}{row})'

    # Group statuses that share an offset so the nesting stays shallow.
    by_offset: dict[int, list[str]] = {}
    for status, days in FOLLOWUP_DAYS.items():
        by_offset.setdefault(days, []).append(status)

    expr = '""'
    for days in sorted(by_offset, reverse=True):
        names = by_offset[days]
        if len(names) == 1:
            cond = f'${g}{row}="{names[0]}"'
        else:
            cond = "OR(" + ",".join(f'${g}{row}="{n}"' for n in names) + ")"
        expr = f"IF({cond},{base}+{days},{expr})"

    return f'=IF(${g}{row}="","",{expr})'


def due_formula(row: int) -> str:
    h = col_letter("next_followup")
    return (
        f'=IF(${h}{row}="","",'
        f'IF(${h}{row}<TODAY(),"OVERDUE",'
        f'IF(${h}{row}=TODAY(),"TODAY","")))'
    )


def days_since_formula(row: int) -> str:
    k = col_letter("last_contact")
    return f'=IF(${k}{row}="","",TODAY()-${k}{row})'


FORMULAS = {
    "priority": priority_formula,
    "next_followup": followup_formula,
    "due": due_formula,
    "days_since": days_since_formula,
}


# --------------------------------------------------------------------------
# Skipped sheet
# --------------------------------------------------------------------------

SKIP_COLUMNS = [
    ("reason", "Why Skipped", 26),
    ("name", "Business Name", 34),
    ("phone", "Phone", 17),
    ("instagram", "Instagram", 18),
    ("category", "Category", 20),
    ("area", "Area", 18),
    ("website", "Website URL", 34),
    ("maps_link", "Maps", 8),
    ("address", "Address", 44),
]


# --------------------------------------------------------------------------
# Call scripts, keyed by what their web presence looks like
# --------------------------------------------------------------------------

DEFAULT_PITCHES = {
    "None": (
        "You have no website at all, so when someone searches for you they "
        "find your competitors instead. I build the site and you own it."
    ),
    "Social Only": (
        "Right now people can only reach you through Instagram. Anyone who "
        "isn't on Instagram, or who searches on Google, can't book you."
    ),
    "Free Builder": (
        "Your current site is on a free builder - it loads slowly, Google "
        "ranks it low, and it doesn't look like a business people pay money to."
    ),
    "Dead Site": (
        "Your website is actually down right now - I checked before calling. "
        "Anyone who clicks it from Google sees an error page."
    ),
    "Real Site": (
        "Your site works, but it's not secure / not mobile-friendly - and most "
        "of your customers are opening it on a phone."
    ),
}

ISSUE_PITCHES = {
    "No HTTPS": (
        "Chrome shows a 'Not secure' warning to anyone who opens your site. "
        "For a clinic that's the first thing a patient sees."
    ),
    "Not mobile-friendly": (
        "On a phone your site needs pinching and zooming. Over 80% of local "
        "searches happen on a phone."
    ),
    "Slow": "Your site takes several seconds to load. Most people leave before it finishes.",
    "No phone on page": "Your number isn't on your own website, so people can't call you from it.",
    "Looks abandoned": "Your site still shows an old copyright year - it reads as closed down.",
}
