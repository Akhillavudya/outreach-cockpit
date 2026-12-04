"""Editing config.yaml from the browser never costs you the rest of the file.

    python tests/test_places.py

The city, state and locality editor writes to the one file `run.py` reads,
and that file is hand-maintained: comments explaining why Bamunimaidan is not
a Tezpur locality, the pacing knobs, the chain list. A writer that quietly
reformats it would be a writer that eventually eats one of those notes and
nobody would notice for a month.

So this checks the property that matters rather than the happy path:

**Nothing but the edited line moves.** After each operation the file is diffed
against what it was, and every line that isn't the one added or removed has to
be byte-identical - comments, blank lines, indentation, the BOM, all of it.

**The parse says what it should.** `cities:`, `localities:` and `states:`
hold exactly what was asked for, every other top-level key is unchanged, and
`run.py`'s own `localities_for` reads the result back.

**A refusal writes nothing.** Duplicates, unknown cities, names with
characters that don't belong in a search query, and a state that isn't one
of India's 28 states or 8 union territories all leave the file untouched.

**A second city can't share a name.** `Pune` under Maharashtra refuses a
second `Pune` under any other state, and says which state the first one is
under.

**A whole researched state imports as one edit.** A file of cities,
localities and states is previewed without writing, then written once - and
the same properties hold across the batch that hold for a single add: no
line of the original removed or rewritten, a city already listed keeps the
state and localities it has, and a refusal anywhere leaves the file alone.

Runs against a copy in a temp folder. Your real config.yaml is opened once,
read-only, to seed it.
"""

from __future__ import annotations

import difflib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cockpit import config, places                      # noqa: E402
from run import localities_for                          # noqa: E402

failures: list[str] = []

# Names the real config.yaml cannot already hold.
#
# This test seeds itself from your actual config.yaml, and that file grows:
# every state you import adds a dozen more real cities and fifty more real
# localities. A fixture that writes `Pune` passes until the day Maharashtra
# is imported and then fails as a duplicate - and the failure reads like a
# bug in places.py rather than a stale name in here. It has happened once
# already, to a Shillong locality called Mawkhar.
#
# So: no real place names in the fixture. Anything that has to be real is
# read out of the file at runtime instead.
CITY = "Zzz Test City"
CITY2 = "Zzz Second Test City"
AREA1 = "Zzz Test Locality One"
AREA2 = "Zzz Test Locality Two"
AREA3 = "Zzz Test Locality Three"


def brief(value) -> str:
    """Whole files and 24-item lists go through here, so a passing run stays
    readable and a failing one still says which value was wrong."""
    text = repr(value)
    return text if len(text) <= 120 else text[:117] + "..."


def check(label: str, got, want) -> None:
    ok = got == want
    print(("  ok    " if ok else "  FAIL  ") + f"{label}: {brief(got)}")
    if not ok:
        failures.append(f"{label}: got {brief(got)}, wanted {brief(want)}")


def check_same(label: str, got: list[str], want: list[str]) -> None:
    """Two line lists, reported as the first line that differs rather than as
    two hundred lines of config.yaml."""
    if got == want:
        print(f"  ok    {label}: {len(got)} lines identical")
        return
    where = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b),
                 min(len(got), len(want)))
    detail = (f"line {where + 1}: {brief(got[where:where + 1])} "
              f"instead of {brief(want[where:where + 1])}")
    print(f"  FAIL  {label}: {detail}")
    failures.append(f"{label}: {detail}")


def raises(label: str, fn, *args) -> None:
    """The refusal is the feature - a bad name has to bounce off this."""
    try:
        fn(*args)
    except places.PlacesError as exc:
        print(f"  ok    {label}: refused - {exc}")
        return
    print(f"  FAIL  {label}: went through, should have been refused")
    failures.append(f"{label}: not refused")


def read_bytes() -> bytes:
    with open(places.CONFIG_YAML, "rb") as fh:
        return fh.read()


def lines_of(raw: bytes) -> list[str]:
    return raw.decode("utf-8-sig").split("\n")


def untouched(label: str, before: bytes, after: bytes,
              added: list[str], removed: list[str]) -> None:
    """Every line other than the ones this operation meant to add or remove
    survives byte for byte, in the same order.

    Done as a real line diff rather than by filtering the two files for the
    expected content: filtering can't tell one blank line from another, so a
    new locality block - which brings a blank line with it - would let a
    whitespace change anywhere in the file slip through as a match.

    The diff itself is the guarantee. If the only opcodes are insertions and
    deletions of exactly these lines, then every other line is `equal`, in
    order, on both sides.
    """
    was, now = lines_of(before), lines_of(after)
    inserted: list[str] = []
    deleted: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, was, now, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        deleted += was[i1:i2]
        inserted += now[j1:j2]

    # Sorted, because a blank line and the block it introduces can be
    # attributed to either side of an insertion point and both are correct.
    check(f"{label}: only these lines added",
          sorted(x.strip() for x in inserted),
          sorted(x.strip() for x in added))
    check(f"{label}: only these lines removed",
          sorted(x.strip() for x in deleted),
          sorted(x.strip() for x in removed))
    check(f"{label}: line count",
          len(now), len(was) + len(added) - len(removed))
    check(f"{label}: BOM kept", after[:3] == b"\xef\xbb\xbf",
          before[:3] == b"\xef\xbb\xbf")
    check(f"{label}: no CRLF introduced", b"\r\n" in after, b"\r\n" in before)


def parsed() -> dict:
    import yaml
    with open(places.CONFIG_YAML, encoding="utf-8-sig") as fh:
        return yaml.safe_load(fh) or {}


def block_creation() -> None:
    """`states:` didn't always exist. The first city ever added to a
    config.yaml that predates it has to create the block from nothing, at
    the end of the file, without losing the file's trailing newline."""
    print("\ncreating the states: block from nothing")
    tmp = tempfile.mkdtemp(prefix="places-block-test-")
    work = os.path.join(tmp, "config.yaml")
    with open(work, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("cities:\n  - Pune\n\nlocalities: {}\n")

    saved_config, saved_places, saved_backup = (
        places.CONFIG_YAML, config.CONFIG_YAML, places.BACKUP_DIR)
    places.CONFIG_YAML = work
    config.CONFIG_YAML = work
    places.BACKUP_DIR = os.path.join(tmp, "backups")
    try:
        places.add_city("Nashik", "Maharashtra")
        text = open(work, encoding="utf-8").read()
        check("states: block created", "states:" in text, True)
        check("new city's state recorded",
              parsed()["states"], {"Nashik": "Maharashtra"})
        check("file still ends with a newline", text.endswith("\n"), True)
        check("original block untouched", parsed()["cities"], ["Pune", "Nashik"])
    finally:
        places.CONFIG_YAML, config.CONFIG_YAML, places.BACKUP_DIR = (
            saved_config, saved_places, saved_backup)
        shutil.rmtree(tmp, ignore_errors=True)


def only_inserted(label: str, before: bytes, after: bytes,
                  added: list[str]) -> None:
    """The import only ever inserts: no line of the original is removed or
    rewritten, and the lines that appear are exactly these.

    Blank lines are left out of both sides. A new city's block brings one
    with it, and difflib can attribute that blank to either side of the
    insertion point - both readings are correct, and neither says anything
    about whether a real line survived.
    """
    was, now = lines_of(before), lines_of(after)
    inserted: list[str] = []
    deleted: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, was, now, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        deleted += [x for x in was[i1:i2] if x.strip()]
        inserted += [x for x in now[j1:j2] if x.strip()]

    check(f"{label}: nothing removed or rewritten", deleted, [])
    check(f"{label}: only these lines added",
          sorted(x.strip() for x in inserted), sorted(added))
    check(f"{label}: BOM kept", after[:3] == b"\xef\xbb\xbf",
          before[:3] == b"\xef\xbb\xbf")
    check(f"{label}: no CRLF introduced", b"\r\n" in after, b"\r\n" in before)


def bulk_import() -> None:
    """A researched state file arrives as fifty to a hundred cities at once.

    That is one edit to config.yaml, not two hundred, and the properties are
    the same ones every other write has to hold: a preview writes nothing, a
    refusal writes nothing, a city already listed keeps the state and the
    localities it already has, and every line the file didn't mean to touch
    is still there afterwards.
    """
    print("\nimporting a researched state file")
    real = os.path.join(ROOT, "config.yaml")
    tmp = tempfile.mkdtemp(prefix="places-import-test-")
    work = os.path.join(tmp, "config.yaml")
    shutil.copy2(real, work)

    saved = (places.CONFIG_YAML, config.CONFIG_YAML, places.BACKUP_DIR)
    places.CONFIG_YAML = work
    config.CONFIG_YAML = work
    places.BACKUP_DIR = os.path.join(tmp, "backups")

    # The one city in the file that has to be real, read out of the config
    # rather than named here - it stands for "already on the list, with
    # localities of its own", and which city that is depends on what you
    # have imported.
    seed = parsed()
    have = next(c for c in seed["cities"] if seed["localities"].get(c))
    have_areas = seed["localities"][have]
    have_state = seed["states"][have]

    # Deliberately mixed: two new cities, one already on the list under its
    # own state, one new city with no localities at all, and four lines that
    # have to be refused without costing the other four their import.
    payload = f"""
# A researched state - researched 2026-08-15
cities:
  - {CITY}               # a new city, with localities
  - {CITY2}              # a new city, none researched yet
  - {have}               # already on the list
  - {CITY}               # the same city twice in one file
  - Nowhere/Bad          # a slash - can't go in a search query
  - Unstated             # no entry under states:

localities:
  {CITY}:
    - {AREA1}
    - {AREA2}
    - {AREA3}
  {have}:
    - {have_areas[0]}    # already listed under this city
    - {AREA1}            # new
  Nowhere/Bad:
    - Somewhere

states:
  {CITY}: Maharashtra
  {CITY2}: Maharashtra
  {have}: {have_state}
  Nowhere/Bad: Maharashtra
"""

    try:
        before = read_bytes()

        plan = places.plan_import(payload)
        check("preview: cities offered",
              [(r["city"], r["action"], len(r["add"])) for r in plan["cities"]],
              [(CITY, "add", 3), (CITY2, "add", 0), (have, "extend", 1)])
        check("preview: totals", plan["totals"],
              {"add": 2, "extend": 1, "skip": 0, "localities": 4,
               "rejected": 3})
        check("preview: what it refused",
              sorted(r["name"] for r in plan["rejected"]),
              sorted(["Nowhere/Bad", CITY, "Unstated"]))
        check("a preview writes nothing", read_bytes(), before)

        report = places.import_places(payload)
        after = read_bytes()
        check("the write did what the preview said", report["totals"],
              plan["totals"])

        only_inserted("import", before, after, [
            f"- {CITY}", f"- {CITY2}",                          # cities:
            f"{CITY}:", f"- {AREA1}", f"- {AREA2}", f"- {AREA3}",  # a new block
            f"- {AREA1}",                          # into the existing block
            f"{CITY}: Maharashtra", f"{CITY2}: Maharashtra",    # states:
        ])

        data = parsed()
        check("appended in file order, nothing reordered",
              data["cities"][-2:], [CITY, CITY2])
        check("the new city's localities", data["localities"][CITY],
              [AREA1, AREA2, AREA3])
        check("run.py reads them back", localities_for(data, CITY),
              [AREA1, AREA2, AREA3])
        check("a city with none listed stays city-wide",
              localities_for(data, CITY2), [])
        check("the existing city kept its own, and gained one",
              data["localities"][have], have_areas + [AREA1])
        check("a duplicate locality wasn't written twice",
              data["localities"][have].count(have_areas[0]), 1)
        check("the existing city's state was not overwritten",
              data["states"][have], have_state)
        check("the new cities are stated",
              [data["states"][CITY], data["states"][CITY2]],
              ["Maharashtra", "Maharashtra"])
        check("nothing refused got in",
              [c for c in data["cities"] if "Nowhere" in c or c == "Unstated"],
              [])

        was, now = yaml_of(before), data
        for key in was:
            if key in ("cities", "localities", "states"):
                continue
            check(f"`{key}:` untouched", now[key], was[key])
        check("no section invented", sorted(now) == sorted(was), True)

        text = after.decode("utf-8-sig")
        check("the Bamunimaidan note survived",
              "Bamunimaidan used to be listed" in text, True)
        check("the file still ends with a newline", text.endswith("\n"), True)

        # The same file twice is the normal accident - a second click, or a
        # re-run after adding two cities by hand. It has to be a refusal
        # rather than a second copy of everything.
        raises("importing the same file again", places.import_places, payload)
        check("the refusal wrote nothing", read_bytes(), after)

        raises("a file that isn't YAML", places.plan_import, "\tnot: [yaml")
        raises("a file with no cities:", places.plan_import, "categories:\n  - x\n")
        raises("a file of nothing but refusals", places.plan_import,
               "cities:\n  - A/B\nstates:\n  A/B: Goa\n")
        raises("more cities than one import takes", places.plan_import,
               "cities:\n" + "".join(
                   f"  - City {i}\n" for i in range(places.MAX_IMPORT_CITIES + 1)))
        check("none of those wrote anything", read_bytes(), after)
    finally:
        places.CONFIG_YAML, config.CONFIG_YAML, places.BACKUP_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)


def yaml_of(raw: bytes) -> dict:
    import yaml
    return yaml.safe_load(raw.decode("utf-8-sig")) or {}


def main() -> int:
    real = os.path.join(ROOT, "config.yaml")
    if not os.path.exists(real):
        print("no config.yaml to copy - nothing to test")
        return 0

    tmp = tempfile.mkdtemp(prefix="places-test-")
    work = os.path.join(tmp, "config.yaml")
    shutil.copy2(real, work)

    # Point the module at the copy. Both names, because places.py reads
    # CONFIG_YAML directly and config.py caches its parse by mtime.
    places.CONFIG_YAML = work
    config.CONFIG_YAML = work
    places.BACKUP_DIR = os.path.join(tmp, "backups")

    original = read_bytes()
    start = parsed()
    other_keys = {k: v for k, v in start.items()
                  if k not in ("cities", "localities", "states")}
    has_states_block = "states" in start

    try:
        print("\nrejecting a state that isn't one of India's")
        raises("not a state", places.clean_state, "Narnia")
        check("case and spacing normalised",
              places.clean_state("  maharashtra  "), "Maharashtra")

        print("\nadding a city, with its state")
        before = read_bytes()
        places.add_city(f"  {CITY}  ", "maharashtra")   # whitespace/case cleaned
        after = read_bytes()
        added_lines = [f"- {CITY}"] + ([f"{CITY}: Maharashtra"] if has_states_block
                                    else ["states:", f"{CITY}: Maharashtra"])
        removed_lines = [] if has_states_block else []
        untouched("add city", before, after, added_lines, removed_lines)
        check("city on the list", parsed()["cities"][-1], CITY)
        check("state recorded", parsed()["states"][CITY], "Maharashtra")
        check("nothing else moved",
              {k: v for k, v in parsed().items()
               if k not in ("cities", "localities", "states")}, other_keys)

        print("\nrefusing the ones that should be refused")
        raises("duplicate city", places.add_city, CITY.lower(), "Maharashtra")
        raises("empty name", places.add_city, "   ", "Maharashtra")
        raises("newline in name", places.add_city, f"{CITY}\ncities: []",
               "Maharashtra")
        raises("script-ish name", places.add_city, f"{CITY}<script>", "Maharashtra")
        raises("too long", places.add_city, "P" * 80, "Maharashtra")
        raises("not a real state", places.add_city, "Nagpur", "Narnia")
        raises("locality for unknown city", places.add_localities, "Narnia", ["X"])
        raises("locality of nothing", places.remove_locality, CITY, AREA1)
        raises("state for unknown city", places.set_state, "Narnia", "Bihar")
        check("file unchanged by refusals", read_bytes(), after)

        print("\na second city can't share a name")
        try:
            places.add_city(CITY.upper(), "Bihar")
            failures.append("duplicate under a different state: not refused")
            print("  FAIL  duplicate under a different state: went through")
        except places.PlacesError as exc:
            names_state = "Maharashtra" in str(exc)
            check("refusal names the existing state", names_state, True)
            print(f"  ok    duplicate under a different state: refused - {exc}")

        print("\nre-tagging a city that already has a state")
        places.set_state(CITY, "Bihar")
        check("state changed", parsed()["states"][CITY], "Bihar")
        places.set_state(CITY.lower(), "Maharashtra")   # put it back
        check("state changed back", parsed()["states"][CITY], "Maharashtra")

        print("\nadding localities to a city that has none")
        before = read_bytes()
        result = places.add_localities(CITY, [AREA1, AREA2, AREA1])
        after = read_bytes()
        check("added", result["added"], [AREA1, AREA2])
        check("duplicate in the same paste skipped", result["skipped"], [AREA1])
        untouched("new locality block", before, after,
                  [f"{CITY}:", f"- {AREA1}", f"- {AREA2}", ""], [])
        check("localities read back", parsed()["localities"][CITY],
              [AREA1, AREA2])
        check("run.py agrees", localities_for(parsed(), CITY),
              [AREA1, AREA2])

        print("\nadding to a city that already has a block")
        # Both names are derived from the file rather than written in. The
        # fixture is a copy of the real config.yaml, and a locality named
        # here is one that stops meaning what it was chosen to mean the day
        # you add it for real - "Mawkhar" was a name no Shillong block had
        # until a Meghalaya import put it there, and it took this test with
        # it. `NEW` cannot collide; `DUP` is whatever the city already has.
        NEW = "Zzz Test Locality"
        DUP = start["localities"]["Shillong"][0].lower()
        before = read_bytes()
        places.add_localities("Shillong", [NEW])
        after = read_bytes()
        untouched("existing block", before, after, [f"- {NEW}"], [])
        check("appended, not reordered", parsed()["localities"]["Shillong"],
              start["localities"]["Shillong"] + [NEW])
        # Case-insensitively, because Police Bazar and police bazar are one
        # place and two of them would be two Google searches for the same
        # street.
        raises("duplicate locality", places.add_localities, "Shillong", [DUP])

        print("\nremoving one locality")
        before = read_bytes()
        places.remove_locality("Shillong", NEW)
        after = read_bytes()
        untouched("remove locality", before, after, [], [f"- {NEW}"])
        check("back to where it started", parsed()["localities"]["Shillong"],
              start["localities"]["Shillong"])

        print("\nremoving a city that still has localities")
        # The whole block goes, blank line and all, and so does its states:
        # entry. Checked before the tidier path below because this is the one
        # that leaves a gap behind if the blank line above the block isn't
        # taken with it.
        before = read_bytes()
        places.remove_city(CITY)
        after = read_bytes()
        untouched("remove city with a block", before, after, [],
                  [f"- {CITY}", f"{CITY}:", f"- {AREA1}", f"- {AREA2}", "",
                   f"{CITY}: Maharashtra"])
        check("off the list", CITY in parsed()["cities"], False)
        check("its block went too", CITY in parsed()["localities"], False)
        check("its state went too", CITY in parsed()["states"], False)
        check("byte for byte, straight after an add",
              read_bytes() == original, True)

        print("\nremoving the last locality drops the block")
        places.add_city(CITY, "Maharashtra")
        places.add_localities(CITY, [AREA1, AREA2])
        places.remove_locality(CITY, AREA1)
        places.remove_locality(CITY, AREA2)
        check("no empty key left behind", CITY in parsed()["localities"], False)
        check("city still listed", CITY in parsed()["cities"], True)
        check("state still recorded", parsed()["states"][CITY], "Maharashtra")
        check("run.py falls back to a city-wide search",
              localities_for(parsed(), CITY), [])

        print("\nremoving a city with no localities")
        places.remove_city(CITY)
        check("off the list", CITY in parsed()["cities"], False)
        check("its state went too", CITY in parsed()["states"], False)

        print("\nback to the byte we started with")
        check_same("file restored exactly", lines_of(read_bytes()),
                   lines_of(original))
        check("byte for byte", read_bytes() == original, True)

        print("\nthe comments are still there")
        text = read_bytes().decode("utf-8-sig")
        check("Bamunimaidan note survived", "Bamunimaidan used to be listed" in text, True)
        check("locality rationale survived", "One Google Maps search per locality" in text, True)

        print("\nbackups")
        check("copies kept", len(os.listdir(places.BACKUP_DIR)) > 0, True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    block_creation()
    bulk_import()

    print()
    if failures:
        print(f"{len(failures)} FAILURE(S)")
        for line in failures:
            print("  - " + line)
        return 1
    print("all good - config.yaml survives every edit intact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
