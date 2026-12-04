"""Starting `python run.py` from the browser, without changing how it runs.

The rule from the plan is that the UI shells out to the exact command line you
would type. So this is a supervised subprocess, not an import: same argv, same
cwd, same interpreter. If the CLI works, this works, and when the CLI changes
behaviour the UI inherits it for free.

What this module adds around that subprocess is the three things a browser
needs and a terminal already has:

    preflight   refuse in a second, for the reasons that otherwise cost ten
                minutes and a wasted scrape
    a log       every stdout line kept in memory for the live stream and
                appended to data/runs/<id>.log so a refresh replays it
    an ending   the `runs` row closed out with the numbers parsed from
                run.py's own output - no new instrumentation inside run.py

One run at a time, always. Playwright wants one browser and Google wants a
polite pace; two concurrent sweeps get you blocked, not finished sooner.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading

from .config import (DB_PATH, OUTPUT, ROOT, RUNS_DIR, categories as
                     config_categories, cities as config_cities)
from .db import connect

# The lead generator's own helpers, imported rather than reimplemented: the
# preflight has to agree with what run.py will actually do a moment later.
# Read-only use - nothing here writes through them.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from src.backup import is_locked          # noqa: E402
from src.util import slugify              # noqa: E402

WINDOWS = os.name == "nt"

# A scrape prints a line or two per locality, so a full city sweep is in the
# hundreds. The cap is here so a runaway loop can't eat the server's memory;
# the log file on disk is never truncated.
MAX_LINES = 8000


class RunRefused(Exception):
    """Preflight said no. The message is written to be read by a person."""


# --------------------------------------------------------------------------
# Reading run.py's output
#
# These patterns are the contract with the CLI, and they are the only one.
# run.py already prints exactly the numbers worth storing, so the runner reads
# its console output rather than asking it to report progress some new way.
# --------------------------------------------------------------------------

UPSERTED = re.compile(r"^\s*(\d+) new, (\d+) refreshed\s*$")
ON_LIST = re.compile(r"^\s*(\d+) on the call list, (\d+) on SKIPPED\s*$")

# One locality finishing, printed by src/sources/maps_scraper.py as
#     "    Laitumkhrah: 7 new  (34 so far)"
# Four leading spaces and the "N new (M so far)" tail together are what keep
# this off the two-space category lines, which are shaped the same way.
LOCALITY = re.compile(r"^ {4}(?P<area>.+?): \d+ new\s+\(\d+ so far\)\s*$")

# Coarse phase, for the header above the console. Order matters only in that
# the last line to match wins.
STEPS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"localities in "), "sweeping localities"),
    (re.compile(r"searching Google Maps"), "searching"),
    (re.compile(r"from cache"), "reading cache"),
    (re.compile(r"^\s*checking \d+ websites"), "checking websites"),
    (re.compile(r"building workbook"), "writing workbook"),
    (re.compile(r"on the call list"), "done"),
)


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _db():
    """A short-lived connection. Short-lived because sqlite3 connections are
    not shareable across threads and the pump thread writes the closing row."""
    return connect(DB_PATH)


def workbook_path(city: str) -> str:
    """Where run.py will write this city's workbook. Same rule it uses."""
    return os.path.join(OUTPUT, f"{slugify(city)}.xlsx")


# --------------------------------------------------------------------------
# One run
# --------------------------------------------------------------------------

class Run:
    """A live `run.py` and everything known about it.

    Owned by the module-level registry below; there is at most one unfinished
    instance at a time.
    """

    def __init__(self, run_id: int, argv: list[str], log_path: str):
        self.id = run_id
        self.argv = argv
        self.log_path = log_path
        self.lines: list[str] = []
        self.dropped = 0
        self.step = "starting"
        self.finished = False
        self.cancelled = False
        self.leads_new: int | None = None
        self.leads_updated: int | None = None
        self.on_list: int | None = None
        # Insertion-ordered and de-duplicated: the same locality is searched
        # once per category, and "which localities did this run reach" is a
        # question about the sweep, not about the categories inside it.
        self.localities: dict[str, None] = {}
        self.exit_code: int | None = None
        self.started_at = _now()
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self._log = None          # opened on the first line, closed at the end

    # -- output -----------------------------------------------------------

    def _record(self, text: str) -> None:
        for pattern, step in STEPS:
            if pattern.search(text):
                self.step = step
                break
        if (m := UPSERTED.match(text)):
            self.leads_new, self.leads_updated = int(m[1]), int(m[2])
        elif (m := ON_LIST.match(text)):
            self.on_list = int(m[1])
        elif (m := LOCALITY.match(text)):
            self.localities[m["area"]] = None

    def _append(self, text: str) -> None:
        with self.lock:
            self._record(text)
            if len(self.lines) < MAX_LINES:
                self.lines.append(text)
            else:
                self.dropped += 1
            self._write(text)

    def _write(self, text: str) -> None:
        """Mirror to data/runs/<id>.log. Line-buffered, so a browser that
        reconnects mid-run replays from disk rather than from nothing.

        Called with the lock held. A disk problem must not take the run down
        with it - the live stream is still working, so drop the handle and
        keep going.
        """
        try:
            if self._log is None:
                self._log = open(self.log_path, "a", encoding="utf-8",
                                 errors="replace", buffering=1)
            self._log.write(text + "\n")
        except OSError:
            self._log = None

    def note(self, text: str) -> None:
        """A line from the runner itself rather than from run.py. Prefixed in
        the console so it is never mistaken for the scraper's own output."""
        self._append(text)

    def tail(self, start: int) -> tuple[list[str], bool]:
        """Lines from `start` onward, plus whether more can still arrive.

        Both under one lock: the finaliser appends the last line and sets
        `finished` while holding it, so a caller can never be told the run is
        over while a line it has not seen is still in flight.
        """
        with self.lock:
            return self.lines[start:], self.finished

    # -- lifecycle --------------------------------------------------------

    def pump(self) -> None:
        """Read stdout to EOF, then close the run out. Runs on its own thread.

        stderr is folded into stdout deliberately: a traceback belongs in the
        console you are watching, in the order it happened, not in a place
        nobody looks.
        """
        assert self.proc and self.proc.stdout
        try:
            for raw in self.proc.stdout:
                self._append(raw.rstrip("\r\n"))
        except Exception as exc:                       # pragma: no cover
            self.note(f"[runner] lost the output stream: {exc!r}")
        finally:
            code = self.proc.wait()
            self._finish(code)

    def _finish(self, code: int, chain: bool = True) -> None:
        """Close this run out. `chain` starts whatever was queued behind it -
        off for a run that never started, because the caller that failed to
        spawn it is already inside the queue loop."""
        self.exit_code = code
        # A cancelled run exits non-zero because CTRL_BREAK raises inside it.
        # That is not a failure, and calling it one would put a red row in the
        # history for something you did on purpose.
        status = "cancelled" if self.cancelled else ("done" if code == 0 else "failed")
        self._append(f"[runner] {status} (exit {code})")
        with self.lock:
            self.finished = True
            if self._log:
                self._log.close()
                self._log = None
        db = _db()
        try:
            db.execute(
                """UPDATE runs SET status = ?, finished_at = ?, exit_code = ?,
                                   leads_new = ?, leads_updated = ?, on_list = ?,
                                   localities_done = ?
                    WHERE id = ?""",
                (status, _now(), code, self.leads_new, self.leads_updated,
                 self.on_list, json.dumps(list(self.localities)), self.id))
            db.commit()
        finally:
            db.close()

        # The gate is free again. Whatever was waiting behind this run goes
        # now, on this thread, so a queued state sweep needs nobody at the
        # keyboard between cities. Guarded: this run is already recorded, and
        # a problem with the *next* one must not take the pump thread down
        # with an exception nobody is there to catch.
        if chain:
            try:
                _start_next()
            except Exception as exc:                   # noqa: BLE001
                # Not into this run's log - it is closed, and this is not
                # about this run.
                print(f"[runner] could not start the next queued run: {exc}")

    def cancel(self) -> None:
        """Ask it to stop the way Ctrl-C would, then insist.

        CTRL_BREAK on Windows because CTRL_C cannot be delivered to another
        process group; the child was spawned into its own group precisely so
        this lands on it and its Playwright children rather than on uvicorn.
        Anything already written to data/cache/ survives, so a re-run resumes.
        """
        if self.finished or not self.proc:
            return
        self.cancelled = True
        self.note("[runner] cancelling...")
        try:
            if WINDOWS:
                os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGINT)
        except (OSError, ProcessLookupError) as exc:
            self.note(f"[runner] signal failed ({exc!r}), killing")
            self.proc.kill()
            return
        threading.Timer(10.0, self._force).start()

    def _force(self) -> None:
        """A scrape mid-page-load can ignore an interrupt. Ten seconds is
        patience enough."""
        if self.proc and self.proc.poll() is None:
            self.note("[runner] still alive after 10s - killing")
            self.proc.kill()


# --------------------------------------------------------------------------
# Registry: at most one run
# --------------------------------------------------------------------------

# Re-entrant, because a launch that fails closes its own run out, and closing
# a run out is what starts the next queued one - on the same thread, with the
# gate already in hand.
_gate = threading.RLock()
_active: Run | None = None


def active() -> Run | None:
    """The current run, or None. A finished run stays here so its log can be
    served from memory until the next one starts."""
    return _active


def busy() -> Run | None:
    run = _active
    return run if run and not run.finished else None


# --------------------------------------------------------------------------
# Preflight
#
# Every check here answers in under a second, and every one of them is a
# failure run.py would otherwise hit minutes in - the workbook lock is checked
# after the scrape, which is the worst possible time to find out.
# --------------------------------------------------------------------------

def _nothing_running() -> None:
    if (run := busy()):
        raise RunRefused(
            f"Run #{run.id} is still going ({run.step}). One scrape at a time "
            "- Google starts blocking when you sweep in parallel. Queue this "
            "one instead and it starts the moment that finishes."
        )


def _known_city(city: str) -> str:
    """Check the city is one run.py will accept, and return how it spells it.

    Case-insensitive, because everywhere else in the app matches a city
    COLLATE NOCASE and being told `shillong` "isn't in config.yaml" reads as a
    missing city rather than a capital letter. The canonical spelling is what
    goes into argv: `run.py` takes the localities and the Maps search term
    from that exact string, so it must be the one in `cities:`, not the one
    that was typed.
    """
    known = config_cities()
    if not known:
        return city
    for name in known:
        if name.casefold() == city.casefold():
            return name
    raise RunRefused(
        f"{city!r} isn't in config.yaml. Add it on the Generate page "
        "first - run.py takes its localities from there."
    )


def _workbook_free(city: str) -> None:
    book = workbook_path(city)
    if is_locked(book):
        raise RunRefused(
            f"{os.path.basename(book)} is open in Excel. Close it first - "
            "the run would scrape for ten minutes and then refuse to write."
        )


def _categories_ok(cats: list[str], all_categories: bool,
                   limit: int | None = None) -> None:
    """The checks that are about the request rather than about the machine.

    Separated out because a queued run is validated twice: once when you ask
    for it, so a typo is refused while you are still looking at the form, and
    once when its turn comes. These are the half that cannot change in
    between; a workbook left open in Excel is the half that can.
    """
    if not all_categories:
        if not cats:
            raise RunRefused("Pick at least one category, or tick all of them.")
        offered = set(config_categories())
        unknown = [c for c in cats if c not in offered]
        if offered and unknown:
            raise RunRefused(
                f"Not in config.yaml: {', '.join(unknown)}. "
                "The categories list is what run.py will accept."
            )

    if limit is not None and not 1 <= limit <= 2000:
        raise RunRefused("Limit has to be between 1 and 2000, or left empty.")


def preflight(city: str, cats: list[str], all_categories: bool,
              limit: int | None = None) -> str:
    """Everything checked before a scrape starts. Returns the canonical city."""
    _nothing_running()
    city = _known_city(city)
    _categories_ok(cats, all_categories, limit)
    _workbook_free(city)
    return city


# --------------------------------------------------------------------------
# Starting
# --------------------------------------------------------------------------

def build_argv(city: str, cats: list[str], all_categories: bool, refresh: bool,
               limit: int | None, no_website_check: bool) -> list[str]:
    """The command line, exactly as you would type it.

    -u because run.py prints progress as it happens and a pipe would otherwise
    buffer the whole city sweep into one lump at the end.
    """
    argv = [sys.executable, "-u", "run.py", "--city", city]
    if all_categories:
        argv.append("--all-categories")
    else:
        for c in cats:
            argv += ["--category", c]
    if refresh:
        argv.append("--refresh")
    if limit:
        argv += ["--limit", str(limit)]
    if no_website_check:
        argv.append("--no-website-check")
    return argv


def _insert_run(city: str, stored: list[str], argv: list[str],
                status: str) -> tuple[int, str]:
    """A `runs` row and the log path that goes with it. Returns (id, path)."""
    os.makedirs(RUNS_DIR, exist_ok=True)
    db = _db()
    try:
        cur = db.execute(
            """INSERT INTO runs (city, categories, argv, status, started_at)
               VALUES (?, ?, ?, ?, ?)""",
            (city, json.dumps(stored), json.dumps(argv), status, _now()))
        run_id = int(cur.lastrowid)
        log_path = os.path.join(RUNS_DIR, f"{run_id}.log")
        db.execute("UPDATE runs SET log_path = ? WHERE id = ?",
                   (log_path, run_id))
        db.commit()
    finally:
        db.close()
    return run_id, log_path


def _spawn(run_id: int, log_path: str, argv: list[str]) -> dict:
    """Start the subprocess for a row that already exists. Gate held.

    Split out from `_launch` because a queued run's row was written minutes
    ago and only this half is left to do when its turn comes.
    """
    global _active

    db = _db()
    try:
        db.execute("UPDATE runs SET status = 'running', started_at = ? "
                   " WHERE id = ?", (_now(), run_id))
        db.commit()
    finally:
        db.close()

    run = Run(run_id, argv, log_path)
    run.note(f"$ {' '.join(argv[1:])}")

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    kwargs: dict = {}
    if WINDOWS:
        # Its own process group, so cancel can deliver CTRL_BREAK to the
        # scrape without also interrupting the server hosting this page.
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    try:
        run.proc = subprocess.Popen(
            argv, cwd=ROOT, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            **kwargs)
    except OSError as exc:
        run.note(f"[runner] could not start: {exc!r}")
        run._finish(-1, chain=False)
        _active = run
        raise RunRefused(f"Could not start run.py: {exc}") from exc

    db = _db()
    try:
        db.execute("UPDATE runs SET pid = ? WHERE id = ?",
                   (run.proc.pid, run_id))
        db.commit()
    finally:
        db.close()

    threading.Thread(target=run.pump, name=f"run-{run_id}",
                     daemon=True).start()
    _active = run

    return get(run_id) or {}


def _launch(city: str, stored: list[str], argv: list[str]) -> dict:
    """Insert the row, spawn, start reading. Call with `_gate` held.

    Everything after the preflight is identical whether the command is a
    scrape or a workbook rebuild - same registry, same one-at-a-time gate,
    same log file, same SSE stream - so it is written once here.
    """
    run_id, log_path = _insert_run(city, stored, argv, "running")
    return _spawn(run_id, log_path, argv)


def start(city: str, cats: list[str], all_categories: bool = False,
          refresh: bool = False, limit: int | None = None,
          no_website_check: bool = False) -> dict:
    """Preflight, then spawn a scrape. Returns the `runs` row."""
    with _gate:
        city = preflight(city, cats, all_categories, limit)
        return _launch(
            city,
            ["*"] if all_categories else list(cats),
            build_argv(city, cats, all_categories, refresh, limit,
                       no_website_check),
        )


# --------------------------------------------------------------------------
# The run queue
#
# One scrape at a time is not negotiable - two parallel sweeps get you blocked
# by Google rather than finished sooner. Being the scheduler for it was never
# part of that: nine cities meant nine runs of tens of minutes each, every one
# of them needing you at the keyboard to start the next.
#
# So the gate stays exactly as it is and the waiting moves into the database.
# A queued run is a `runs` row at status `queued` with its argv already built;
# when the current run finishes, its own pump thread starts the next one.
# --------------------------------------------------------------------------

def enqueue(cities: list[str], cats: list[str], all_categories: bool = False,
            refresh: bool = False, limit: int | None = None,
            no_website_check: bool = False) -> dict:
    """Accept a list of cities and work them one after another.

    Everything that can be checked now is checked now - an unknown city or a
    category that isn't in config.yaml is refused while you are still looking
    at the form, not forty minutes later when its turn comes. What cannot be
    checked now is whether a workbook will be open in Excel then; that is
    re-checked at launch, and a city refused for it fails on its own without
    taking the rest of the sweep down.

    The first city starts immediately if nothing is running. Returns the rows
    that were created, in order.
    """
    _categories_ok(cats, all_categories, limit)

    wanted: list[str] = []
    for raw in cities:
        name = _known_city((raw or "").strip())
        if name not in wanted:                    # the same city twice is a typo
            wanted.append(name)
    if not wanted:
        raise RunRefused("Pick at least one city.")

    stored = ["*"] if all_categories else list(cats)
    created: list[dict] = []
    with _gate:
        for city in wanted:
            argv = build_argv(city, cats, all_categories, refresh, limit,
                              no_website_check)
            run_id, _ = _insert_run(city, stored, argv, "queued")
            created.append(get(run_id) or {})
        _start_next()

    # Re-read: the first one is running by now and says so.
    return {"runs": [get(r["id"]) or r for r in created]}


def pending() -> list[dict]:
    """Runs waiting their turn, oldest first."""
    db = _db()
    try:
        rows = db.execute(
            "SELECT * FROM runs WHERE status = 'queued' ORDER BY id").fetchall()
    finally:
        db.close()
    return [_row(r) for r in rows]


def _next_queued() -> tuple[int, str, str, list[str]] | None:
    db = _db()
    try:
        row = db.execute(
            "SELECT id, city, log_path, argv FROM runs "
            " WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    finally:
        db.close()
    if not row:
        return None
    return (row["id"], row["city"], row["log_path"],
            json.loads(row["argv"] or "[]"))


def _abandon(run_id: int, log_path: str, why: str) -> None:
    """Close a queued run out without ever starting it.

    Marked `failed` rather than skipped, and the reason is written into its
    log, because a city that silently never ran is a city you find out about
    by counting leads a week later.
    """
    try:
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(f"[runner] not started: {why}\n")
    except OSError:
        pass
    db = _db()
    try:
        db.execute(
            "UPDATE runs SET status = 'failed', finished_at = ? WHERE id = ?",
            (_now(), run_id))
        db.commit()
    finally:
        db.close()


def _start_next() -> dict | None:
    """Start the oldest queued run, if the gate is free.

    Called from `enqueue` and from `Run._finish`. Re-runs the machine-side
    preflight: the city was valid when you asked for it, but the workbook may
    have been opened in Excel since. A refusal ends that one run and moves on
    to the next rather than stalling the whole queue.
    """
    with _gate:
        while not busy():
            nxt = _next_queued()
            if not nxt:
                return None
            run_id, city, log_path, argv = nxt
            try:
                _known_city(city)
                _workbook_free(city)
            except RunRefused as exc:
                _abandon(run_id, log_path, str(exc))
                continue
            try:
                return _spawn(run_id, log_path or
                              os.path.join(RUNS_DIR, f"{run_id}.log"), argv)
            except RunRefused:
                # `_spawn` already closed this row out. Try the next city
                # rather than letting one bad launch end the sweep.
                continue
        return None


def rebuild(city: str) -> dict:
    """Write this city's workbook again from what is already in the database.

    `--rebuild-only` scrapes nothing: run.py reads `leads`, applies the two
    CSVs, and writes the call sheet - merging back whatever you had typed into
    the columns you own, which is what `tests/test_roundtrip.py` guards. So
    the only preflights that apply are the three that are about the machine
    rather than about a scrape: one run at a time, a city run.py knows, and a
    workbook that isn't open in Excel.

    Stored with no categories, because it worked all of them and picking one
    would be a lie about what produced the file. The `--rebuild-only` in
    `argv` is what tells the history what this run was.
    """
    city = (city or "").strip()
    with _gate:
        _nothing_running()
        city = _known_city(city)
        _workbook_free(city)
        return _launch(
            city, [],
            [sys.executable, "-u", "run.py", "--city", city, "--rebuild-only"],
        )


def cancel(run_id: int) -> dict:
    """Stop a run, whether it has started or is still waiting its turn."""
    run = busy()
    if run and run.id == run_id:
        run.cancel()
        return get(run_id) or {}

    # A queued run has no process to signal - dropping it is one UPDATE, and
    # it must stay possible, or a state sweep you started by mistake can only
    # be stopped one city at a time as each begins.
    db = _db()
    try:
        cur = db.execute(
            "UPDATE runs SET status = 'cancelled', finished_at = ? "
            " WHERE id = ? AND status = 'queued'", (_now(), run_id))
        db.commit()
        dropped = cur.rowcount
    finally:
        db.close()
    if not dropped:
        raise RunRefused(f"Run #{run_id} isn't running or queued.")
    return get(run_id) or {}


def cancel_pending() -> int:
    """Drop everything still waiting. The running one is left alone - it is
    mid-scrape, and stopping that is a separate, deliberate act."""
    db = _db()
    try:
        cur = db.execute(
            "UPDATE runs SET status = 'cancelled', finished_at = ? "
            " WHERE status = 'queued'", (_now(),))
        db.commit()
        return cur.rowcount
    finally:
        db.close()


def resume() -> dict | None:
    """Start the queue moving again.

    Deliberately not called at startup. `uvicorn --reload` restarts on every
    file save, and a server boot that silently launches Playwright is a
    surprise you'd hit a dozen times an afternoon. So a queue that outlived a
    restart is reported by `pending()` and waits for someone to say go.
    """
    return _start_next()


# --------------------------------------------------------------------------
# Reading runs back
# --------------------------------------------------------------------------

def _row(row) -> dict:
    """A `runs` row as the UI talks about it."""
    run = _active if (_active and _active.id == row["id"]) else None
    argv = json.loads(row["argv"] or "[]")
    keys = row.keys()

    # Live from the run object while it is going, off the row once it has
    # finished - the column is written by `_finish`, so mid-run it is still
    # NULL and the console has already scrolled past the lines it came from.
    if run and not run.finished:
        done = list(run.localities)
    else:
        stored = row["localities_done"] if "localities_done" in keys else None
        try:
            done = json.loads(stored) if stored else []
        except ValueError:
            done = []

    return {
        "id": row["id"],
        "city": row["city"],
        "categories": json.loads(row["categories"] or "[]"),
        "argv": argv,
        # Derived rather than stored: the command is the record of what ran,
        # and a second column saying the same thing is a second column that
        # can disagree with it.
        "rebuild": "--rebuild-only" in argv,
        "status": row["status"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "exit_code": row["exit_code"],
        "leads_new": row["leads_new"],
        "leads_updated": row["leads_updated"],
        "on_list": row["on_list"],
        # Which localities this run actually searched. Empty for a city-wide
        # run and for one served entirely from cache - neither of those
        # prints a per-locality line, and claiming otherwise would be a
        # number that reads like coverage and isn't.
        "localities_done": done,
        # Live-only, so history rows report the step they ended on rather
        # than pretending to still be moving.
        "step": run.step if run and not run.finished else None,
        "live": bool(run and not run.finished),
        "queued": row["status"] == "queued",
    }


def get(run_id: int) -> dict | None:
    db = _db()
    try:
        row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    finally:
        db.close()
    return _row(row) if row else None


def recent(limit: int = 25) -> list[dict]:
    db = _db()
    try:
        rows = db.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
    finally:
        db.close()
    return [_row(r) for r in rows]


def step_of(run_id: int) -> str | None:
    """The phase a live run is in, or None once it has finished.

    The stream watches this so the badge above the console keeps up with the
    log below it - the run row is fetched once at connect time and would
    otherwise still say `starting` while the website check was running.
    """
    run = _active
    if run and run.id == run_id and not run.finished:
        return run.step
    return None


def log_lines(run_id: int, start: int = 0) -> tuple[list[str], bool]:
    """Output from `start` onward, and whether the run can still produce more.

    In memory while the run is the current one; off disk for anything older,
    which is what makes a browser refresh two days later still show the log.
    """
    run = _active
    if run and run.id == run_id:
        return run.tail(start)

    db = _db()
    try:
        row = db.execute("SELECT log_path FROM runs WHERE id = ?",
                         (run_id,)).fetchone()
    finally:
        db.close()
    path = row["log_path"] if row else None
    if not path or not os.path.exists(path):
        return [], True
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read().splitlines()[start:], True


def reconcile_orphans() -> int:
    """Close out runs the server never saw finish.

    A `running` row at startup means uvicorn was restarted mid-scrape. The
    child was a grandchild of a shell that is gone and nothing is reading its
    output any more, so leaving the row open would block every future run on a
    preflight that can never clear.
    """
    db = _db()
    try:
        rows = db.execute(
            "SELECT id, log_path FROM runs WHERE status = 'running'").fetchall()
        for row in rows:
            path = row["log_path"]
            if path:
                try:
                    with open(path, "a", encoding="utf-8") as log:
                        log.write("[runner] the cockpit restarted while this "
                                  "was running - outcome unknown\n")
                except OSError:
                    pass
        if rows:
            db.execute(
                """UPDATE runs SET status = 'failed', finished_at = ?
                    WHERE status = 'running'""", (_now(),))
            db.commit()
    finally:
        db.close()
    return len(rows)
