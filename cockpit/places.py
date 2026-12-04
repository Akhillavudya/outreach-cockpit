"""Cities, their state, and their localities, edited from the browser.

The store is `config.yaml`, the same file `run.py` reads. That is the whole
point: `run.py` takes a city's localities from `localities:` and nothing else,
so a locality added anywhere but there would be a locality the scraper never
sweeps. One file, one truth, and a city you add in the browser is a city
`python run.py --city <it>` accepts a second later.

`states:` is this module's own block - `run.py` never reads it. It exists
because India has cities that share a name across states (Aurangabad in both
Maharashtra and Bihar, Bilaspur in both Chhattisgarh and Himachal Pradesh),
and with more than one person adding cities from the browser that collision
gets more likely, not less. `run.py` matches a city by its bare name alone -
the string in `cities:` is what becomes the Google Maps search term and what
gets compared against every address it scrapes - so this module cannot fold
the state into that string without breaking that matching. What it can do,
and does, is refuse a second city with a name already on the list and say
which state the first one is under, and let the browser organise the picker
by state before you ever type a city. `states:` is a flat `City: State` map
for exactly that - navigation and the collision message, nothing `run.py`
touches.

Writing to a file a person edits by hand is the risk here, and the answer is
that this module never rewrites `config.yaml` - it splices lines into it.
Adding a city inserts one line into the `cities:` block; every other byte in
the file, including every comment you wrote and the indentation you happen to
have used, is carried through untouched. Then, before anything reaches disk:

    parse the spliced text, compare every top-level key against the parse of
    what was there before, and refuse the write unless the only things that
    moved are the ones this call meant to move.

So a splice that would corrupt the file cannot be written, and the failure
mode is an error message rather than a config.yaml you have to reconstruct
from memory. A timestamped copy goes to backups/config/ before each write in
any case.

What this deliberately cannot do is reorder or rename. Both are a full
rewrite of a block, which is where comments get eaten; both are also thirty
seconds in a text editor.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading

import yaml

from .config import CONFIG_YAML, ROOT

# The lead generator's own backup helper, imported read-only: it writes to
# backups/, never to anything the generator reads.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from src.backup import snapshot          # noqa: E402

BACKUP_DIR = os.path.join(ROOT, "backups", "config")

# Long enough for "Chhatrapati Sambhajinagar", short enough that a paste
# accident is refused rather than written.
MAX_NAME = 60

# Letters (any script), digits, and the punctuation that turns up in real
# place names: Nongthymmai, GS Road, Mission Chariali, Lal Bagh (Main).
# Everything else is refused - a newline because the name is going into a
# YAML list, a slash because it then goes into a URL path.
_NAME_OK = re.compile(r"^[\w .,'&()-]+$", re.UNICODE)

# One writer at a time. uvicorn serves these handlers on a thread pool, and
# two splices computed against the same original text would lose one of them.
_lock = threading.Lock()


class PlacesError(Exception):
    """Refused. The message is written to be read by a person, like the
    runner's preflight - this is the same kind of no."""


# --------------------------------------------------------------------------
# India's states and union territories - a fixed list, not free text.
#
# Unlike a city, a state is a closed set that has barely changed in a decade
# (Jammu and Kashmir's split into two union territories, 2019, is the last
# one). Free text here would fragment one state into "UP", "U.P." and "Uttar
# Pradesh" and the picker's grouping would stop meaning anything.
# --------------------------------------------------------------------------

INDIA_STATES: tuple[str, ...] = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim",
    "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
    "West Bengal",
    "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi",
    "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
)

_STATES_CASEFOLD = {s.casefold(): s for s in INDIA_STATES}


def clean_state(raw: str) -> str:
    """One of the 28 states or 8 union territories, in its canonical
    spelling - grouping by state only works if every city under Maharashtra
    actually says `Maharashtra`."""
    name = " ".join((raw or "").split())
    canonical = _STATES_CASEFOLD.get(name.casefold())
    if not canonical:
        raise PlacesError(
            f"{name!r} isn't one of India's states or union territories.")
    return canonical


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

def clean(raw: str, what: str = "city") -> str:
    """The name as it will be written. Whitespace collapsed, nothing else."""
    name = " ".join((raw or "").split())
    if not name:
        raise PlacesError(f"A {what} needs a name.")
    if len(name) > MAX_NAME:
        raise PlacesError(
            f"{name[:24]}... is {len(name)} characters. A {what} name has to "
            f"be {MAX_NAME} or fewer.")
    if not _NAME_OK.match(name):
        raise PlacesError(
            f"{name!r} has characters a {what} name can't have. Letters, "
            "digits, spaces and . , ' & ( ) - only.")
    return name


def _same(a: str, b: str) -> bool:
    """Case-insensitive, because Police Bazar and police bazar are one place
    and two of them would be two Google searches for the same street."""
    return a.casefold() == b.casefold()


# --------------------------------------------------------------------------
# Reading the file as text
# --------------------------------------------------------------------------

def _read() -> tuple[str, bool]:
    """The file, and whether it starts with a BOM.

    The BOM is carried through because config.yaml has one - written by
    whatever editor first touched it - and silently dropping it would be this
    module changing a byte it was not asked to change.
    """
    with open(CONFIG_YAML, "rb") as fh:
        raw = fh.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw[3:].decode("utf-8") if bom else raw.decode("utf-8"), bom


def _parse(text: str) -> dict:
    try:
        return yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise PlacesError(f"config.yaml doesn't parse as YAML right now: {exc}")


def _write(text: str, bom: bool) -> None:
    snapshot(CONFIG_YAML, BACKUP_DIR)
    tmp = CONFIG_YAML + ".tmp"
    # newline="" so the LF endings written here stay LF on Windows rather than
    # becoming CRLF and rewriting every line in the file.
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(("﻿" if bom else "") + text)
    os.replace(tmp, CONFIG_YAML)


# --------------------------------------------------------------------------
# Finding blocks in the text
#
# Enough YAML awareness to locate a list and its indentation, and no more.
# The verification step below is what makes that safe: this can afford to be
# simple because nothing it produces is written unless it parses to exactly
# the intended structure.
# --------------------------------------------------------------------------

_TOP_KEY = re.compile(r"^([A-Za-z_][\w-]*):\s*(#.*)?$")
_SUB_KEY = re.compile(r"^(\s+)([^\s#][^:]*?):\s*(#.*)?$")
_ITEM = re.compile(r"^(\s+)-\s*(.*?)\s*$")
# A one-line `City: State` entry - unlike _SUB_KEY, the value sits on the
# same line rather than opening a nested block underneath it.
_FLAT_KV = re.compile(r"^(\s+)([^\s#][^:]*?):[ \t]+(\S.*?)\s*$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _top_block(lines: list[str], key: str) -> tuple[int, int] | None:
    """(index of the `key:` line, index just past its last indented line).

    Trailing blank lines and any comment sitting at column 0 fall outside the
    block - a comment flush left after a list introduces whatever comes next,
    which is why the note about localities stays attached to `localities:`
    when a city is appended to `cities:` above it.
    """
    for i, line in enumerate(lines):
        m = _TOP_KEY.match(line)
        if not m or m.group(1) != key:
            continue
        j, end = i + 1, i + 1
        while j < len(lines):
            if not lines[j].strip():
                j += 1
                continue
            if not lines[j][:1].isspace():
                break
            j += 1
            end = j
        return i, end
    return None


def _sub_block(lines: list[str], lo: int, hi: int,
               city: str) -> tuple[int, int, int] | None:
    """A city's block inside `localities:` - (key line, end, key indent)."""
    for i in range(lo, hi):
        m = _SUB_KEY.match(lines[i])
        if not m or not _same(_scalar(m.group(2)), city):
            continue
        depth = len(m.group(1))
        j, end = i + 1, i + 1
        while j < hi:
            if not lines[j].strip():
                j += 1
                continue
            if _indent(lines[j]) <= depth:
                break
            j += 1
            end = j
        return i, end, depth
    return None


def _scalar(raw: str) -> str:
    """The string a YAML scalar means. `- No` is the reason this isn't
    `raw.strip()`: YAML reads it as False, and a place called No would
    otherwise never match itself."""
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw.strip()
    return value if isinstance(value, str) else raw.strip()


def _emit(name: str) -> str:
    """The name as a YAML scalar - quoted only when it has to be.

    Plain where plain round-trips, because the file is hand-edited and a list
    where one entry is suddenly quoted looks like something went wrong.
    """
    try:
        parsed = yaml.safe_load(name)
    except yaml.YAMLError:
        parsed = None
    plain = (
        isinstance(parsed, str) and parsed == name
        and not name[:1] in "#-?:&*!|>%@`\"'[]{},"
        and ": " not in name and " #" not in name
    )
    return name if plain else json.dumps(name, ensure_ascii=False)


def _items(lines: list[str], lo: int, hi: int) -> list[tuple[int, str, str]]:
    """(line index, indent, value) for each `- item` in the range."""
    out = []
    for i in range(lo, hi):
        m = _ITEM.match(lines[i])
        if m:
            out.append((i, m.group(1), _scalar(m.group(2))))
    return out


def _insert_item(lines: list[str], lo: int, hi: int, name: str,
                 fallback_indent: str) -> None:
    """Append `- name` to the list in [lo, hi), matching its indentation."""
    items = _items(lines, lo, hi)
    indent = items[-1][1] if items else fallback_indent
    at = items[-1][0] + 1 if items else lo
    lines.insert(at, f"{indent}- {_emit(name)}")


def _kv_items(lines: list[str], lo: int, hi: int) -> list[tuple[int, str, str, str]]:
    """(line index, indent, key, value) for each `key: value` in the range."""
    out = []
    for i in range(lo, hi):
        m = _FLAT_KV.match(lines[i])
        if m:
            out.append((i, m.group(1), _scalar(m.group(2)), _scalar(m.group(3))))
    return out


def _insert_kv(lines: list[str], lo: int, hi: int, key: str, value: str,
              fallback_indent: str) -> None:
    """Append `key: value` to the flat map in [lo, hi)."""
    entries = _kv_items(lines, lo, hi)
    indent = entries[-1][1] if entries else fallback_indent
    at = entries[-1][0] + 1 if entries else lo
    lines.insert(at, f"{indent}{_emit(key)}: {_emit(value)}")


def _splice_localities(lines: list[str], city: str, names: list[str]) -> None:
    """Append `names` under `city` inside `localities:`, creating the city's
    block if it hasn't got one.

    Shared by the one-city editor and the bulk import so there is a single
    implementation of where a locality line goes - the import writes a
    thousand of these in one edit and must put them exactly where adding one
    by hand would have.
    """
    block = _top_block(lines, "localities")
    if not block:
        raise PlacesError(
            "config.yaml has no `localities:` section. Add one by hand "
            "and this page will take it from there.")
    top, end = block

    found = _sub_block(lines, top + 1, end, city)
    if found:
        start, stop, depth = found
        for name in names:
            _insert_item(lines, start + 1, stop, name, " " * (depth + 2))
            stop += 1
        return

    # A city with no block yet. Written at the indentation its neighbours
    # use, so the file still reads as one hand wrote it.
    depth = 2
    for i in range(top + 1, end):
        if (m := _SUB_KEY.match(lines[i])):
            depth = len(m.group(1))
            break
    block_lines = [f"{' ' * depth}{_emit(city)}:"]
    block_lines += [f"{' ' * (depth + 2)}- {_emit(n)}" for n in names]
    lines[end:end] = [""] + block_lines


def _ensure_top_block(lines: list[str], key: str) -> tuple[int, int]:
    """Like `_top_block`, but creates an empty `key:` section at the end of
    the file first if there isn't one - `states:` is the first block this
    module ever has to introduce rather than only edit."""
    block = _top_block(lines, key)
    if block:
        return block
    # `lines` came from `text.split("\n")`, so a file that ends with a single
    # newline - nearly all of them - ends in one empty element. Put it back
    # after the new header, rather than losing the file's trailing newline.
    had_trailing_newline = bool(lines) and lines[-1] == ""
    while lines and not lines[-1].strip():
        lines.pop()
    lines.append("")
    idx = len(lines)
    lines.append(f"{key}:")
    if had_trailing_newline:
        lines.append("")
    return idx, idx + 1


# --------------------------------------------------------------------------
# Reading the structure back
# --------------------------------------------------------------------------

def _cities_of(data: dict) -> list[str]:
    return [str(c) for c in (data.get("cities") or []) if c is not None]


def _localities_of(data: dict) -> dict[str, list[str]]:
    block = data.get("localities") or {}
    if not isinstance(block, dict):
        return {}
    out = {}
    for city, areas in block.items():
        out[str(city)] = [str(a).strip() for a in (areas or [])
                          if a is not None and str(a).strip()]
    return out


def _states_of(data: dict) -> dict[str, str]:
    block = data.get("states") or {}
    if not isinstance(block, dict):
        return {}
    return {str(c): str(s) for c, s in block.items()
            if c is not None and s is not None and str(s).strip()}


def cities() -> list[str]:
    """Every city `run.py` will accept, in config order."""
    text, _ = _read()
    return _cities_of(_parse(text))


def places() -> list[dict]:
    """Each city with its locality list and state, in config order. `state`
    is None for a city added before this block existed - it is still a real
    city `run.py` will scrape, just not yet grouped in the picker."""
    text, _ = _read()
    data = _parse(text)
    areas = _localities_of(data)
    states_map = _states_of(data)
    return [{"city": c, "localities": areas.get(c, []), "state": states_map.get(c)}
            for c in _cities_of(data)]


# --------------------------------------------------------------------------
# Editing
#
# Every operation follows the same three steps - splice, prove, write - so
# they share one function and none of them can skip the middle step.
# --------------------------------------------------------------------------

# Sections this module is allowed to introduce where none existed before.
# `states:` is the newest of the three - the first city ever added from the
# browser on a file with no `states:` block yet is what creates it.
_OWNED_SECTIONS = {"cities", "localities", "states"}


def _prove(before: dict, text: str, cities_want: list[str],
           localities_want: dict[str, list[str]],
           states_want: dict[str, str]) -> None:
    """Refuse the write unless the spliced text parses to exactly what was
    intended, and nothing outside `cities:`/`localities:`/`states:` moved."""
    after = _parse(text)

    if set(before) - set(after):
        raise PlacesError(
            "that edit would have removed a section from config.yaml. "
            "Nothing was written.")
    if (set(after) - set(before)) - _OWNED_SECTIONS:
        raise PlacesError(
            "that edit would have added a section to config.yaml. "
            "Nothing was written.")
    for key in before:
        if key in ("cities", "localities", "states"):
            continue
        if after[key] != before[key]:
            raise PlacesError(
                f"that edit would also have changed `{key}:` in config.yaml. "
                "Nothing was written.")
    if _cities_of(after) != cities_want:
        raise PlacesError(
            "the city list didn't come out as intended. Nothing was written.")
    if _localities_of(after) != localities_want:
        raise PlacesError(
            "the locality lists didn't come out as intended. "
            "Nothing was written.")
    if _states_of(after) != states_want:
        raise PlacesError(
            "the state map didn't come out as intended. Nothing was written.")


def _edit(mutate) -> None:
    """Splice, prove, write - under the one writer lock.

    `mutate(lines, data)` edits `lines` in place and returns the (cities,
    localities, states) it says the file should now hold. All three come
    from the same call so the check is against what this operation meant,
    not against a re-read of what it just wrote.
    """
    with _lock:
        text, bom = _read()
        before = _parse(text)
        lines = text.split("\n")
        cities_want, localities_want, states_want = mutate(lines, before)
        spliced = "\n".join(lines)
        _prove(before, spliced, cities_want, localities_want, states_want)
        _write(spliced, bom)


def add_city(raw_city: str, raw_state: str) -> str:
    """Add a city to `cities:`, tagged with its state in `states:`. Returns
    the name as written.

    A state is required rather than optional: it's what lets a second
    Aurangabad or Bilaspur be refused with a sentence that says where the
    first one already is, instead of silently merging two different cities'
    localities under one key.
    """
    name = clean(raw_city, "city")
    state = clean_state(raw_state)

    def mutate(lines: list[str], data: dict):
        existing = _cities_of(data)
        states_map = _states_of(data)
        for other in existing:
            if _same(other, name):
                where = states_map.get(other)
                raise PlacesError(
                    f"{other} is already on the list"
                    + (f" (under {where})" if where else "") + ".")
        block = _top_block(lines, "cities")
        if not block:
            raise PlacesError(
                "config.yaml has no `cities:` section to add to. Add one by "
                "hand and this page will take it from there.")
        _insert_item(lines, block[0] + 1, block[1], name, "  ")

        s_block = _ensure_top_block(lines, "states")
        _insert_kv(lines, s_block[0] + 1, s_block[1], name, state, "  ")

        return existing + [name], _localities_of(data), {**states_map, name: state}

    _edit(mutate)
    return name


def set_state(raw_city: str, raw_state: str) -> dict:
    """Tag an existing city with its state, or change it - for a city added
    before `states:` existed, or one you got wrong the first time."""
    city = clean(raw_city, "city")
    state = clean_state(raw_state)

    def mutate(lines: list[str], data: dict):
        existing = _cities_of(data)
        match = next((c for c in existing if _same(c, city)), None)
        if match is None:
            raise PlacesError(f"{city} isn't on the list.")

        states_map = _states_of(data)
        s_block = _ensure_top_block(lines, "states")
        key = next((k for k in states_map if _same(k, match)), None)
        if key is not None:
            i = next(i for i, _, k, _ in _kv_items(lines, s_block[0] + 1, s_block[1])
                     if _same(k, key))
            indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
            lines[i] = f"{indent}{_emit(match)}: {_emit(state)}"
        else:
            _insert_kv(lines, s_block[0] + 1, s_block[1], match, state, "  ")
            key = match

        return existing, _localities_of(data), {**states_map, key: state}

    _edit(mutate)
    return {"city": city, "state": state}


def remove_city(raw: str) -> str:
    """Take a city off the list, along with its localities.

    Its leads stay in the database - this is a statement about where you are
    working now, not a delete. Scrape it again and it comes back with the
    rows it already had.
    """
    name = clean(raw, "city")

    def mutate(lines: list[str], data: dict):
        existing = _cities_of(data)
        match = next((c for c in existing if _same(c, name)), None)
        if match is None:
            raise PlacesError(f"{name} isn't on the list.")

        drop: set[int] = set()
        block = _top_block(lines, "cities")
        if block:
            for i, _, value in _items(lines, block[0] + 1, block[1]):
                if _same(value, match):
                    drop.add(i)

        areas = _localities_of(data)
        sub_key = next((k for k in areas if _same(k, match)), None)
        block = _top_block(lines, "localities")
        if block and sub_key is not None:
            found = _sub_block(lines, block[0] + 1, block[1], sub_key)
            if found:
                start, stop, _ = found
                # The blank line above the block goes with it. Otherwise
                # adding a city, giving it localities and removing it again
                # leaves a gap behind - a small thing that accumulates in a
                # file you also edit by hand.
                if start and not lines[start - 1].strip():
                    start -= 1
                drop.update(range(start, stop))

        states_map = _states_of(data)
        state_key = next((k for k in states_map if _same(k, match)), None)
        block = _top_block(lines, "states")
        if block and state_key is not None:
            for i, _, key, _value in _kv_items(lines, block[0] + 1, block[1]):
                if _same(key, state_key):
                    drop.add(i)

        for i in sorted(drop, reverse=True):
            del lines[i]

        return ([c for c in existing if c != match],
                {k: v for k, v in areas.items() if k != sub_key},
                {k: v for k, v in states_map.items() if k != state_key})

    _edit(mutate)
    return name


def add_localities(raw_city: str, names: list[str]) -> dict:
    """Add one or more localities to a city.

    Bulk because the natural way to fill a new city is to paste a list, and
    doing that one HTTP request at a time would splice the file ten times.
    """
    city = clean(raw_city, "city")
    wanted = [clean(n, "locality") for n in names]
    if not wanted:
        raise PlacesError("Nothing to add.")

    added: list[str] = []
    skipped: list[str] = []

    def mutate(lines: list[str], data: dict):
        added.clear()
        skipped.clear()

        match = next((c for c in _cities_of(data) if _same(c, city)), None)
        if match is None:
            raise PlacesError(
                f"{city} isn't in `cities:` yet. Add the city first - "
                "run.py only sweeps localities under a city it knows.")

        areas = _localities_of(data)
        key = next((k for k in areas if _same(k, match)), match)
        current = list(areas.get(key, []))

        for name in wanted:
            if any(_same(name, have) for have in current + added):
                skipped.append(name)
            else:
                added.append(name)
        if not added:
            raise PlacesError(
                f"{'That locality is' if len(wanted) == 1 else 'Those are'} "
                f"already listed under {match}.")

        _splice_localities(lines, key, added)

        return _cities_of(data), {**areas, key: current + added}, _states_of(data)

    _edit(mutate)
    return {"city": city, "added": added, "skipped": skipped}


def remove_locality(raw_city: str, raw_name: str) -> dict:
    """Drop one locality. Removing the last one removes the city's block, so
    the city falls back to a single city-wide search rather than sitting there
    as an empty key."""
    city = clean(raw_city, "city")
    name = clean(raw_name, "locality")

    def mutate(lines: list[str], data: dict):
        areas = _localities_of(data)
        key = next((k for k in areas if _same(k, city)), None)
        if key is None:
            raise PlacesError(f"{city} has no localities listed.")
        current = areas[key]
        match = next((a for a in current if _same(a, name)), None)
        if match is None:
            raise PlacesError(f"{name} isn't listed under {key}.")

        block = _top_block(lines, "localities")
        found = _sub_block(lines, block[0] + 1, block[1], key) if block else None
        if not found:
            raise PlacesError(f"Couldn't find {key}'s block in config.yaml.")
        start, stop, _ = found

        remaining = [a for a in current if a != match]
        if remaining:
            drop = [i for i, _, value in _items(lines, start + 1, stop)
                    if _same(value, match)]
            for i in sorted(drop, reverse=True):
                del lines[i]
            left = {**areas, key: remaining}
        else:
            # Take the blank line above the block with it, if we put one there.
            top = start - 1 if start and not lines[start - 1].strip() else start
            del lines[top:stop]
            left = {k: v for k, v in areas.items() if k != key}

        return _cities_of(data), left, _states_of(data)

    _edit(mutate)
    return {"city": city, "removed": name}


# --------------------------------------------------------------------------
# Bulk import
#
# One researched state arrives as a file: fifty to a hundred cities, each
# with a dozen or two localities. Adding that through `add_city` and
# `add_localities` would splice config.yaml two hundred times, leave two
# hundred backups behind, and - the part that actually matters - a failure
# two thirds of the way through would leave the file half imported with
# nothing but the city list to say where it stopped.
#
# So a file is one edit. It is parsed and checked against the config first,
# spliced once, proved once by the same `_prove` every other write goes
# through, and written once. A refusal writes nothing at all.
#
# What the file has to hold is what this module already writes: `cities:`,
# `localities:` and `states:`. Anything else in it is ignored rather than
# refused - the researched files carry comments and a header, and a file
# that also happened to hold a `categories:` block should import its cities,
# not fail. Nothing outside the three blocks is ever read from it, and
# nothing outside them is ever written.
# --------------------------------------------------------------------------

# A paste accident, rather than a state. Bihar has 38 districts and Uttar
# Pradesh 75; a file naming five hundred places is not a state file.
MAX_IMPORT_CITIES = 500
MAX_IMPORT_LOCALITIES = 400


def _entries(text: str) -> tuple[list[dict], list[dict]]:
    """(entries, rejected) read out of an import file. Touches no config.

    Every name is cleaned here, so a bad one is a line in the report rather
    than an exception that costs the other ninety-nine cities their import.
    """
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PlacesError(f"That file doesn't parse as YAML: {exc}")
    if not isinstance(doc, dict):
        raise PlacesError(
            "That file isn't a YAML mapping. It needs `cities:`, "
            "`localities:` and `states:` at the top level, the same three "
            "blocks config.yaml has.")

    raw_cities = doc.get("cities")
    if not isinstance(raw_cities, list) or not raw_cities:
        raise PlacesError("That file has no `cities:` list to import.")
    if len(raw_cities) > MAX_IMPORT_CITIES:
        raise PlacesError(
            f"That file lists {len(raw_cities)} cities. {MAX_IMPORT_CITIES} "
            "is the most one import will take - split it up.")

    areas = _localities_of(doc)
    states_map = _states_of(doc)

    entries: list[dict] = []
    rejected: list[dict] = []
    seen: list[str] = []

    for raw in raw_cities:
        if raw is None:
            continue
        shown = str(raw).strip()
        try:
            name = clean(str(raw), "city")
        except PlacesError as exc:
            rejected.append({"name": shown, "reason": str(exc)})
            continue
        if any(_same(name, other) for other in seen):
            rejected.append({
                "name": name,
                "reason": "listed twice in this file; the first one is the "
                          "one that counts."})
            continue

        key = next((k for k in states_map if _same(k, name)), None)
        if key is None:
            rejected.append({
                "name": name,
                "reason": "no entry under `states:` in this file. A city "
                          "needs a state, or two same-named cities in "
                          "different states can't be told apart."})
            continue
        try:
            state = clean_state(states_map[key])
        except PlacesError as exc:
            rejected.append({"name": name, "reason": str(exc)})
            continue

        seen.append(name)
        wanted: list[str] = []
        area_key = next((k for k in areas if _same(k, name)), None)
        for raw_area in (areas.get(area_key) or [] if area_key else []):
            try:
                area = clean(str(raw_area), "locality")
            except PlacesError as exc:
                rejected.append({
                    "name": f"{name} / {str(raw_area).strip()}",
                    "reason": str(exc)})
                continue
            if any(_same(area, have) for have in wanted):
                continue
            wanted.append(area)
        if len(wanted) > MAX_IMPORT_LOCALITIES:
            rejected.append({
                "name": name,
                "reason": f"{len(wanted)} localities. {MAX_IMPORT_LOCALITIES} "
                          "is the most one city will take."})
            continue

        entries.append({"city": name, "state": state, "localities": wanted})

    if not entries:
        raise PlacesError(
            "Nothing in that file could be imported. "
            + (rejected[0]["reason"] if rejected else ""))
    return entries, rejected


def _plan(entries: list[dict], rejected: list[dict], data: dict) -> dict:
    """What importing these entries would do to the config in `data`.

    A city already on the list is never re-added and never re-stated - the
    file is a proposal, and the config is what you have since edited by hand.
    Its new localities are still offered, because that is the half of a
    re-run that is worth having.
    """
    existing = _cities_of(data)
    areas = _localities_of(data)
    states_map = _states_of(data)

    rows: list[dict] = []
    for entry in entries:
        name = entry["city"]
        match = next((c for c in existing if _same(c, name)), None)
        if match is None:
            rows.append({
                "city": name, "key": name, "state": entry["state"],
                "action": "add", "add": entry["localities"],
                "have": 0, "note": None,
            })
            continue

        key = next((k for k in areas if _same(k, match)), match)
        current = areas.get(key, [])
        fresh = [n for n in entry["localities"]
                 if not any(_same(n, have) for have in current)]
        where = states_map.get(
            next((k for k in states_map if _same(k, match)), ""), None)
        note = f"already listed under {where}" if where else "already listed"
        if where and not _same(where, entry["state"]):
            note = (f"already listed under {where}, not {entry['state']} - "
                    "left as it is")
        rows.append({
            "city": match, "key": key, "state": where or entry["state"],
            "action": "extend" if fresh else "skip", "add": fresh,
            "have": len(current), "note": note,
        })

    totals = {
        "add": sum(1 for r in rows if r["action"] == "add"),
        "extend": sum(1 for r in rows if r["action"] == "extend"),
        "skip": sum(1 for r in rows if r["action"] == "skip"),
        "localities": sum(len(r["add"]) for r in rows),
        "rejected": len(rejected),
    }
    return {"cities": rows, "totals": totals, "rejected": rejected}


def plan_import(text: str) -> dict:
    """What this file would change, without changing anything.

    The point of the preview: a hundred cities is too many to check after
    the fact, and this is the same planner the write uses, run against the
    same config a moment earlier.
    """
    entries, rejected = _entries(text)
    config_text, _ = _read()
    return _plan(entries, rejected, _parse(config_text))


def import_places(text: str) -> dict:
    """Apply a file. One splice, one backup, one proof, one write.

    The plan is recomputed inside the lock rather than carried over from the
    preview: the preview may be minutes old, and what gets written has to be
    decided against the config as it is at the moment of writing.
    """
    entries, rejected = _entries(text)
    report: dict = {}

    def mutate(lines: list[str], data: dict):
        plan = _plan(entries, rejected, data)
        report.clear()
        report.update(plan)

        if not plan["totals"]["add"] and not plan["totals"]["localities"]:
            raise PlacesError(
                "Every city and locality in that file is already in "
                "config.yaml. Nothing was written.")

        cities_want = list(_cities_of(data))
        localities_want = {k: list(v) for k, v in _localities_of(data).items()}
        states_want = dict(_states_of(data))

        for row in plan["cities"]:
            if row["action"] == "add":
                block = _top_block(lines, "cities")
                if not block:
                    raise PlacesError(
                        "config.yaml has no `cities:` section to add to. Add "
                        "one by hand and this page will take it from there.")
                # Recomputed each time round: every insert above shifts every
                # line below it, and `states:` sits at the end of the file.
                _insert_item(lines, block[0] + 1, block[1], row["city"], "  ")
                s_block = _ensure_top_block(lines, "states")
                _insert_kv(lines, s_block[0] + 1, s_block[1],
                           row["city"], row["state"], "  ")
                cities_want.append(row["city"])
                states_want[row["city"]] = row["state"]

            if row["add"]:
                _splice_localities(lines, row["key"], row["add"])
                localities_want[row["key"]] = (
                    localities_want.get(row["key"], []) + row["add"])

        return cities_want, localities_want, states_want

    _edit(mutate)
    return report
