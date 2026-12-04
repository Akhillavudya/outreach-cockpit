# Outreach Cockpit — project plan v2

Supersedes `PLAN.v1.md` (kept for reference). v1's locked decisions all survive; what
changes is that the cockpit stops being a phase-1 test page and becomes the **whole
front door**: generate leads by city + category from the UI, browse them separated by
city then category, and work the day's send queue — all against the same backend.

---

## 1. Where we actually are (verified 2026-08-06, not assumed)

| Piece | State |
|---|---|
| `run.py` + `src/` | Working CLI pipeline: scrape Google Maps → website grade → SQLite → Excel |
| `data/leads.db` | `leads` table, 215 rows — Shillong: Salons & Spas 109, Dental Clinics 12; Tezpur: Salons & Spas 94 |
| `outreach`, `messages` tables | Created, **0 rows** — nothing has been sent yet |
| `cockpit/` | Phase 1 only: `config.py` (field map, verified), `db.py` (read-only), `links.py`, `llm.py` (Gemini), `migrate.py`, `inspect_db.py`, `app.py` with 5 endpoints |
| `cockpit/static/index.html` | Diagnostics page — pick a lead, generate, compare two link schemes. **This is what gets replaced.** |
| Toolchain | Python 3.11.9, Node 22.17, npm 10.9, FastAPI + Playwright installed |

The gap, stated plainly: there is no way to **generate** data from the UI, no
city/category **browser**, no **send loop**, and no **dashboard**. The page that exists
was built to answer two questions (which deep link pre-fills; does Gemini write
acceptable Hinglish), not to be used daily.

---

## 2. Locked decisions (v1, still binding)

1. **`run.py` and `src/` are not touched.** Not refactored, not imported piecemeal, not
   wrapped. The UI shells out to the exact same command line you type today:
   `python run.py --city Shillong --category "Salons & Spas"`. Same scrape, same
   website check, same DB upsert, same workbook. If the CLI works, the UI works.
2. **One database.** `data/leads.db`. The cockpit never writes to `leads`.
3. **Send is manual.** Deep link pre-fills WhatsApp; you press send; you click Sent.
   Nothing auto-sends, ever. Nothing is marked sent that you didn't send.
4. **Gemini free tier** via `google-genai`, model from `GEMINI_MODEL`, key from env.
5. **Hinglish, personalised** from that lead's real fields, few-shot-primed from `PITCH`.
6. **SQLite is truth; Excel is generated output.** No two-way sync.

### New decisions from this round

7. **Frontend = React + Vite + TypeScript + Tailwind + shadcn/ui**, built into
   `cockpit/static/`. Production stays one command (`uvicorn cockpit.app:app`); dev adds
   `npm run dev` with a proxy to `:8000`.
8. **Leads are laid out city tabs → category sections → table.**
9. **Send = today's queue, one lead at a time**, with a daily cap and progress.
10. **Every generate run writes the Excel workbook**, because that is what `run.py` does
    and rule 1 says we don't change it.

---

## 3. Structure

Nothing existing moves. Two additions: a `cockpit/api/` package (the backend grows past
one file) and `ui/` (the frontend source).

```
Lead Generator/
├── run.py                     UNCHANGED
├── config.yaml                UNCHANGED + optional `cockpit:` block (§7)
├── src/                       UNCHANGED  scrape · enrich · store · excel · backup
│
├── cockpit/                   backend
│   ├── app.py                 FastAPI: mount routers, serve built UI, SPA fallback
│   ├── config.py              paths, field map, knobs        [exists, extend]
│   ├── db.py                  lead reads through the map     [exists, extend]
│   ├── links.py               whatsapp:// + wa.me builders   [exists]
│   ├── llm.py                 generate_message, classify_reply [exists, + batch]
│   ├── migrate.py             idempotent DDL                 [exists, + 3 tables]
│   ├── inspect_db.py          schema dump                    [exists]
│   ├── runner.py              NEW  subprocess manager for run.py
│   ├── queue.py               NEW  daily queue builder + cap/ramp
│   ├── outreach.py            NEW  the only writer of outreach state
│   ├── followups.py           NEW  cadence + outcome rules
│   ├── stats.py               NEW  dashboard aggregates
│   ├── api/                   NEW  routers
│   │   ├── meta.py  runs.py  leads.py  queue.py  replies.py  stats.py  excel.py
│   └── static/                built UI (vite output, committed)
│
├── ui/                        NEW  frontend source
│   ├── src/
│   │   ├── pages/    Dashboard · Generate · Leads · Send · Replies
│   │   ├── components/ shadcn primitives + LeadTable, RunConsole, SendCard, CityTabs
│   │   ├── lib/      api client (typed), formatters, keyboard map
│   │   └── main.tsx  routes
│   ├── index.html  vite.config.ts  tailwind.config.ts  package.json
│
└── data/
    ├── leads.db               + runs, drafts, queue_items
    └── runs/<id>.log          NEW  raw stdout per run
```

**Why `api/` splits.** One `app.py` holding scrape orchestration, a send state machine
and stats aggregation is where bugs hide. Routers are thin; the logic lives in
`runner.py` / `queue.py` / `outreach.py` where it can be tested without HTTP.

**Why `outreach.py` is the single writer.** Status can change from four places (sent,
skip, outcome, reply). If each endpoint writes its own UPDATE they will disagree within
a week. One module owns the transition table.

---

## 4. New tables (additive, idempotent, in `migrate.py`)

```sql
-- one row per `python run.py ...` invocation started from the UI
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    city          TEXT NOT NULL,
    categories    TEXT NOT NULL,          -- JSON array; '*' = --all-categories
    argv          TEXT NOT NULL,          -- exact command, for auditability
    status        TEXT NOT NULL,          -- running | done | failed | cancelled
    pid           INTEGER,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    exit_code     INTEGER,
    leads_new     INTEGER,                -- parsed from "N new, M refreshed"
    leads_updated INTEGER,
    on_list       INTEGER,                -- parsed from "K on the call list"
    log_path      TEXT
);

-- AI drafts, kept out of `messages` until you actually send
CREATE TABLE IF NOT EXISTS drafts (
    place_id   TEXT PRIMARY KEY,
    body       TEXT NOT NULL,
    touch      INTEGER NOT NULL DEFAULT 1,   -- 1 opener | 2 issue angle | 3 last
    model      TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

-- today's queue, persisted so a refresh/skip doesn't reshuffle the day
CREATE TABLE IF NOT EXISTS queue_items (
    day       TEXT NOT NULL,              -- YYYY-MM-DD
    place_id  TEXT NOT NULL,
    position  INTEGER NOT NULL,
    reason    TEXT NOT NULL,              -- new | followup
    state     TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | skipped
    PRIMARY KEY (day, place_id)
);
CREATE INDEX IF NOT EXISTS idx_queue_day ON queue_items(day, position);
```

`outreach` and `messages` stay exactly as they are. `leads` is never altered — `migrate.py`
already snapshots `PRAGMA table_info(leads)` before and after to prove it.

---

## 5. Backend: the three pieces that are new

### 5.1 `runner.py` — generating leads from the UI

This is the feature you said was missing. It is a supervised subprocess, not an import.

```
POST /api/runs  {city, categories[], all_categories, refresh, limit, no_website_check}
  → preflight
  → spawn
  → stream
```

**Preflight, before spawning** (each returns 409 with a plain message, costing you
zero minutes instead of ten):
- another run is already going — one at a time, always (Playwright + Google pacing)
- `src.backup.is_locked(workbook_path(city))` — the workbook is open in Excel.
  `output/` currently holds `~$Shillong - Salons & Spas.xlsx` lock files, so this is a
  live failure mode, and `run.py` only discovers it *after* the scrape.
- city not in `config.yaml`, or category not in `config.yaml`

**Spawn:** `[sys.executable, "-u", "run.py", "--city", city, "--category", c, ...]`,
`cwd=ROOT`, `PYTHONIOENCODING=utf-8`, `CREATE_NEW_PROCESS_GROUP` on Windows so cancel can
deliver CTRL_BREAK. `-u` matters: `run.py` prints progress as it happens and buffering
would hold it all until the end.

**Stream:** a reader thread pushes stdout lines into an `asyncio.Queue`; `GET
/api/runs/{id}/stream` serves them as SSE and also appends to `data/runs/<id>.log`, so a
browser refresh replays the log instead of losing it.

**Progress:** `run.py`'s own lines are the progress bar — `sweeping 24 localities`,
`checking 312 websites...`, `41 new, 6 refreshed`, `118 on the call list`. The runner
regexes those into the `runs` row and the UI's summary. No new instrumentation inside
`run.py`.

**Cancel:** CTRL_BREAK → status `cancelled`. Anything already cached under `data/cache/`
survives, so a re-run resumes rather than restarts — that's existing behaviour we get free.

### 5.2 `queue.py` — the day's work

```
today = (follow-ups due on/before today)  ++  (new leads, up to cap - followups)
```
- exclude `donotcall.csv`, `clients.csv`, `closed`, no `phone_norm`, `outreach.status` in
  (won, dnc, cold), `block_flag = 1`
- rank: chains last → prospects (None / Social Only / Free Builder / Dead Site) first →
  more reviews first → higher rating
- persist to `queue_items`; rebuilding the same day returns the stored queue

**Cap and ramp.** Default start **25/day**, +5 each week that block+negative stays under
15% of the last 40 sends, hard ceiling 60. All four numbers are config, and the first one
is a knob I want you to confirm (§10).

### 5.3 `outreach.py` — the state machine

Transitions, in one table, one writer:

| event | status | side effects |
|---|---|---|
| queued | `queued` | — |
| **Sent** | `sent` | `messages(out)`, `attempt_count += 1`, `last_touch_at = now`, next follow-up scheduled, draft consumed, `queue_items.state = sent` |
| Skip | unchanged | `queue_items.state = skipped`; re-offered tomorrow |
| reply pasted | `replied` | `messages(in, classified)`, **follow-up sequence stops** |
| outcome positive/WON | `won` | append `data/clients.csv` via existing `GlobalList` |
| outcome negative / stop / wrong number | `dnc` | append `data/donotcall.csv` |
| outcome not_now | `replied` | +90 days |
| 3rd touch, no reply | `cold` | stop |
| blocked me | `dnc` | `block_flag = 1`, feeds the health warning |

**No-reply cadence:** touch 1 opener → **+3 days** touch 2 (leads with a specific web
issue, different angle) → **+5 days** touch 3 → cold. Post-reply rules reuse the existing
lead-gen logic (Quote Sent +4, Later +90, No Answer tomorrow).

---

## 6. API surface

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/meta` | cities + categories from `config.yaml`, gemini key present, link scheme, cap, today's progress |
| GET | `/api/stats` | dashboard tiles + weekly series |
| GET | `/api/leads/tree` | `[{city, total, prospects, categories:[{name, total, prospects, sent}]}]` — feeds the tabs |
| GET | `/api/leads` | `?city&category&web_status&status&q&sort&page` |
| GET | `/api/leads/{place_id}` | full record + outreach state + message history |
| POST | `/api/runs` | start a generate run |
| GET | `/api/runs` | history (last 50) |
| GET | `/api/runs/{id}/stream` | SSE live log |
| POST | `/api/runs/{id}/cancel` | CTRL_BREAK |
| POST | `/api/queue/build` | build/return today's queue |
| GET | `/api/queue/today` | queue + progress |
| POST | `/api/queue/drafts` | batch-generate messages for the queue (backoff) |
| POST | `/api/leads/{pid}/draft` | regenerate one message |
| POST | `/api/leads/{pid}/links` | both deep links for an edited body |
| POST | `/api/leads/{pid}/sent` | log the send |
| POST | `/api/leads/{pid}/skip` | skip for today |
| POST | `/api/leads/{pid}/outcome` | outcome + CSV writes |
| POST | `/api/leads/{pid}/reply` | classify + store a pasted reply |
| POST | `/api/excel/rebuild` | `run.py --city X --rebuild-only` |

---

## 7. Config additions (`config.yaml`, additive — `run.py` ignores unknown keys)

```yaml
cockpit:
  daily_cap: 25
  ramp_step: 5
  ramp_ceiling: 60
  health_window: 40        # sends to judge block+negative rate over
  health_threshold: 0.15   # above this, warn and stop ramping
  followup_days: [3, 5]    # touch 2, touch 3
  link_scheme: whatsapp    # whatsapp | wa.me
```

---

## 8. Frontend

**Shell.** Left rail: Dashboard · Generate · Leads · Send · Replies. Persistent header
strip showing today's progress (`24 / 30`) and a health dot, because those are the two
numbers that decide whether you should keep going.

**Dashboard** — tiles: pipeline by status, positive replies this week *counted per
business*, block+negative rate over the last N sends (amber/red past threshold), today's
progress. Below: city cards (leads / prospects / sent / replied) and the last 5 runs.

**Generate** — the page that didn't exist:
```
City [ Shillong ▾ ]        Categories  [× Salons & Spas] [× Dental Clinics]  [ All ]
Options  ☐ re-scrape (ignore cache)   ☐ skip website check   Limit [   ]
                                                              [ Start run ]
┌ run #14 · Shillong · Salons & Spas ················ 04:12 ┐
│ Shillong                                                   │
│   Salons & Spas: 24 localities in Shillong                 │
│   sweeping 24 localities                                   │
│   checking 312 websites...                                 │
│   41 new, 6 refreshed                                      │
└────────────────────────────────── [ Cancel ] [ auto-scroll ]┘
```
On finish: a toast (`41 new · 6 refreshed · 118 on the call list`) linking straight to
that city's tab in Leads. Run history table underneath.

**Leads** — city tabs with counts → collapsible category sections with counts and
prospect counts → dense table (business · area · web status · rating/reviews · outreach
status · next follow-up). Row opens a detail drawer: every field, message history, paste-a-reply,
outcome buttons, and a Send button. Search and web/status filters apply within the tab.

**Send** — the day's queue, one card at a time: personalising facts as chips, editable
message box, **Open in WhatsApp**, then `✓ Sent` / `Skip` / outcome. Progress bar and
`24 / 30 today`. Keyboard: `S` sent, `K` skip, `G` regenerate, `→` next. Refuses to go
past the cap without an explicit override.

**Replies** — paste-a-reply inbox: paste text → Gemini classifies → confirm → it stops
the sequence and updates CSVs. Plus a "follow-ups due" list.

**Design direction.** Dark, dense, one accent — a tool you keep open, not a marketing
page. WCAG 2.2 AA contrast, visible focus rings, 44px targets, keyboard-reachable
throughout, `prefers-reduced-motion` honoured. I'll run the `frontend-design` /
`ui-ux-pro-max` skills when building rather than improvising the palette and type scale.

---

## 9. Build order — each phase ships something usable

| Phase | Deliverable | Acceptance test (DONE only when this passes) |
|---|---|---|
| **A** Foundation ✅ | `migrate.py` adds 3 tables; `api/` split; `ui/` scaffold with shell + routing; app serves built UI | **PASSED** — see §12 |
| **B** Generate ✅ | `runner.py`, runs API + SSE, Generate page, run history | **PASSED** — see §13 |
| **C** Leads ✅ | tree/list/detail endpoints, city tabs → category sections → table + drawer | **PASSED** — see §14 |
| **D** Send ✅ | queue builder, drafts, send/skip, deep links, Send page | **PASSED on a sandbox copy** — the three tables agree; the one part only you can do is noted in §15 |
| **E** Replies ✅ | classify, reply logging, cadence, CSV writes | **PASSED on a sandbox copy** — see §16 |
| **F** Health ✅ | stats endpoint, dashboard tiles, warning, Excel rebuild button | **PASSED** — 178 assertions in `tests/test_stats.py`, see §17 |

B is first after the foundation because generating by city + category is the thing you
can't do at all right now. D is where the tool starts earning.

---

## 10. Open items I need from you (not blockers for A–C)

1. **Deep link scheme** — still untested on your machine. Phase 1's page exists to answer
   this; one click tells us whether `whatsapp://` or `wa.me` pre-fills. Needed by D.
2. **Starting daily cap** — plan assumes 25/day, +5/week, ceiling 60. Say the word if
   you'd rather start at 20 or 30.
3. **Gemini key** — ~~is `GEMINI_API_KEY` set in `.env`?~~ **Resolved 2026-08-06.** Set in
   `.env`, live-verified against `gemini-flash-latest`, `/api/meta` reports
   `gemini_key: true`. The key is in the env file only; it appears nowhere in code
   and `.env` is not tracked.

## 11. Guardrails (these override convenience)


- Never auto-send. Never mark sent what you didn't send.
- Never write to `leads` or any existing lead-gen table/column. New tables + the two CSVs only.
- Never modify `run.py` or `src/`. The UI shells out; if the CLI changes behaviour, that's a bug.
- No two-way Excel sync. Excel is generated output.
- One scrape run at a time. Preflight before spawning, never after.
- Gemini key in env, never in code. DONE vs PLANNED reported honestly, every time.

---

## 12. Phase A — shipped 2026-08-06

**Acceptance test: passed.** `python -m cockpit.migrate` run twice, second run a no-op,
`leads` still 21 columns / 215 rows both times. `npm run build` → 4 files in
`cockpit/static/` → `uvicorn cockpit.app:app` serves the shell at `/`. The lead-gen
round-trip test (`python tests/test_roundtrip.py`) still passes, confirming `src/` is
untouched.

**Backend**
- `migrate.py` creates `runs`, `drafts`, `queue_items` + `idx_queue_day` and
  `idx_runs_started`, and makes `data/runs/`. Still additive, still refuses to report
  success if a single `leads` column moved.
- `config.py` grew a mtime-cached `config.yaml` reader (`cities()`, `categories()`,
  `localities()`) and `settings()`, which overlays the optional `cockpit:` block on the
  §7 defaults. Editing config.yaml takes effect without a restart.
- `cockpit/api/` split into `meta.py`, `leads.py`, `replies.py`. `app.py` now only wires
  routers and serves the SPA; `ROUTERS` is the one list to append to.
- `GET /api/meta` is the shell's single boot request: cities, categories, pool size,
  total scraped, per-city counts, migration state, key presence, cap, today's progress.

**Frontend** — `ui/`, React 19 + Vite 6 + TS + Tailwind v4, built into `cockpit/static/`.
Shell with left rail, five routes, header strip, error boundary. Dashboard shows real
numbers only; the other four pages name their phase and give the command that does the
same job today.

**Design.** Cold slate ground, brass accent, IBM Plex Sans + Plex Mono with every number
set in mono. Deliberately *not* the green-on-near-black of the old page. The signature is
the **tally strip**: the day's cap drawn as tick marks grouped in fives, filled amber for
sent, hollow for skipped. It carries per-item state in the width of a progress bar.

**Verified in the browser, not assumed:** `/`, `/generate` and a hard-refreshed deep link
all render; per-city counts match `SELECT city, COUNT(*)` (Shillong 121, Tezpur 94 = 215);
at a 320px viewport the page does not scroll horizontally and every tap target is ≥44px.

### Deviations from the plan above

1. **Tailwind v4, so there is no `tailwind.config.ts`** (§3 lists one). v4 is CSS-first —
   the tokens live in the `@theme` block at the top of `ui/src/index.css`, which is now
   the one file that decides the look.
2. **`cockpit/static/index.html` moved to `cockpit/checks.html`, served at `/checks`.**
   Vite owns `cockpit/static/` and empties it on every build. The page still works and is
   still the way to answer open item §10.1.
3. **Phase-1 endpoints renamed** to fit the per-lead shape: `/api/generate` →
   `POST /api/leads/{place_id}/draft`, `/api/links` → `POST /api/leads/{place_id}/links`,
   `/api/classify` → `POST /api/replies/classify`. `checks.html` was updated to match.
4. **Added beyond the plan:** `idx_runs_started` (the run history sorts by it), and a
   React error boundary — a shape mismatch between API and bundle otherwise renders a
   black rectangle with nothing to go on.

### Open items still open

- **§10.1 deep-link scheme** — untested. `http://127.0.0.1:8000/checks` answers it in one
  click. Needed before phase D.
- **§10.2 daily cap** — running with the assumed 25. The tally strip draws whatever the
  cap is, so changing it is a one-line edit to `config.yaml`.
- **§10.3 Gemini key** — confirmed **not set**: `/api/meta` reports `gemini_key: false`.
  A–C don't care; D and E are dead without it.

---

## 13. Phase B — shipped 2026-08-06

**Acceptance test: passed**, on the real database and the real workbook.

| What the plan asked | What happened |
|---|---|
| Start a run from the browser | Run #4, `Shillong / Salons & Spas`, started from the Generate page |
| Watch real log lines arrive | Run #6 streamed `109 from cache across 24 localities` → `checking 109 websites...` → `98 of 109 have no real website` live, phase badge tracking each step |
| Rows in `leads.db` | 109 rows refreshed, `last_updated` = today, total still 215 (nothing new to find in a 5-day-old cache) |
| A rewritten workbook | `output/Shillong.xlsx` rewritten, previous copy in `backups/Shillong_2026-08-06_*.xlsx` |
| Workbook locked → refused in <1s | **6.5 ms**, HTTP 409: *"Shillong.xlsx is open in Excel. Close it first - the run would scrape for ten minutes and then refuse to write."* Tested with a real deny-write handle, the way Excel holds a file |

Also verified: cancel (`CTRL_BREAK` → status `cancelled`, exit `0xC000013A`, workbook untouched); a
second run refused while one is going; a page load mid-run reattaching to it; an
old run's log replaying from `data/runs/<id>.log` after a server restart; no
console errors.

**Backend**
- `runner.py` — preflight, spawn, stream, parse, cancel. The subprocess is
  `[sys.executable, "-u", "run.py", ...]` with `cwd=ROOT`, in its own process
  group so cancel lands on the scrape and not on uvicorn. Every stdout line goes
  to memory *and* `data/runs/<id>.log`. `run.py`'s own output is the progress
  bar: `41 new, 6 refreshed` and `118 on the call list` are regexed into the
  `runs` row, and nothing was added to `run.py` to make that work.
- Preflight refuses, in under 10ms: a run already going · workbook open in Excel
  (via `src.backup.is_locked`, imported rather than reimplemented so it can't
  drift) · city or category not in `config.yaml` · a silly `--limit`.
- `api/runs.py` — `POST /api/runs`, `GET /api/runs`, `GET /api/runs/{id}`,
  `GET /api/runs/{id}/stream` (SSE), `POST /api/runs/{id}/cancel`.
- `app.py` gained a lifespan hook: a `running` row left by a killed server is
  closed out at startup, otherwise the one-at-a-time preflight would block
  forever on a run that ended days ago.
- `db.connect` now sets `busy_timeout = 5000`, because a scrape started from the
  UI is a second process writing to `leads.db`.

**Frontend** — `Generate.tsx`, `RunConsole.tsx`, `useRunStream.ts`, `controls.tsx`,
`format.ts`. City select, category chips, `--refresh` / `--no-website-check` /
`--limit`, then the live console and the last 25 runs. Clicking any history row
replays its log from disk.

**Design.** The form's own output is the command it will run, printed under it in
mono and updated as you click — the page's promise is that it shells out to
exactly what you would type, so it shows you. The console keeps the surveyor's
palette: brass for the command echo and the totals, faint italics for the
runner's own lines, alarm red only for tracebacks. Follow-the-tail switches
itself off when you scroll up.

### Deviations from the plan above

1. **`step` is streamed as its own SSE event.** The plan only described lines and
   the final row, so the phase badge above the console sat on `starting` for the
   whole run. Caught in the browser, fixed: the stream emits `event: step` on the
   four or five occasions a run changes phase.
2. **`POST /api/excel/rebuild` (§6) was not built.** It is `run.py --rebuild-only`
   through the same runner and belongs with the dashboard button in phase F.
3. **Not added to the `runs` table:** the workbook path printed by `run.py`. It is
   in the log; adding a column for it would have been the first change to §4's
   schema and it buys nothing yet.

### Open items still open

- **§10.1 deep-link scheme** and **§10.2 daily cap** — unchanged from phase A.
- **Runs #1–#3 in the history are test artifacts** from proving the subprocess
  machinery against a stub `run.py`. They are harmless but they are not real
  scrapes; `DELETE FROM runs WHERE id <= 3` removes them.
- **Untested by design:** a live Google Maps sweep. Every run above came from the
  5-day-old locality cache, so nothing in phase B has yet been proved against a
  category that has to hit Google — `Shillong / Dental Clinics` is the one to try.

---

## 14. Phase C — shipped 2026-08-06

**Acceptance test: passed**, and measured in the browser rather than against the
API alone.

| What the plan asked | What happened |
|---|---|
| Every one of the 215 leads is reachable | Walked both city tabs in a real page: **215 rows rendered, 215 distinct `place_id`s** across three category sections |
| Counts per city+category match `SELECT city, category, COUNT(*)` | Shillong 121 (Salons & Spas 109, Dental Clinics 12) · Tezpur 94. Tab counts, section counts, API totals and the raw SQL agree on all three |
| Detail drawer | Opens from any row, deep-links via `?lead=`, shows every scraped field plus outreach state and message history |

The number that matters here: **60 of the 215 leads have no phone number.** The
phase-1 `/api/leads` ran everything through `db.messageable()`, so a browser
built on it would have silently shown 155 rows and called it all of them. The
browsing queries deliberately apply no filter the caller didn't ask for;
"can this be messaged" is a column and a filter, not a precondition.

**Backend**
- `db.py` grew four browsing functions — `tree`, `search`, `detail`,
  `to_outreach` — and `SORTS`, a whitelist of order-by clauses because `sort`
  arrives from a query string. Still no writes in the module.
- `tree()` is one `GROUP BY` over the whole table with no `WHERE`, so its
  numbers *are* `SELECT city, category, COUNT(*)` rather than something that
  has to be kept in step with it.
- Everything is bound, never formatted in. `?q=%' OR 1=1 --` returns 0 rows,
  and a search for `100%` finds the literal, because `LIKE` gets an `ESCAPE`.
- `outreach` is `LEFT JOIN`ed everywhere and defaults to `new`, so the UI never
  handles two shapes — which is why the status column already works with an
  empty `outreach` table.
- `api/leads.py`: `GET /api/leads/tree`, `GET /api/leads` (city · category ·
  web · status · q · contactable · sort · page), `GET /api/leads/{place_id}`.
  `/tree` is declared before `/{place_id}` — FastAPI matches in order, and
  "tree" is a perfectly good place_id as far as a path parameter knows.
- `config.py` FIELDS gained `address`, `hours`, `call_window`, `first_seen`,
  `last_updated` for the drawer. Read-only additions to the mapping.

**Frontend** — `pages/Leads.tsx`, `components/LeadTable.tsx`,
`components/LeadDrawer.tsx`, `lib/leads.ts`. City tabs → collapsible category
sections → a seven-column table → a modal detail panel. The city lives in the
path and the filters in the query string, so a narrowed-down view — including
which lead is open — is a URL you can keep. Filters follow you when you switch
city; the open lead does not, because it belongs to the city you left.

**Design.** The colour logic is inverted on purpose: brass marks a *weak* web
presence, because that is the lead worth pitching, and a real website is dim.
That is the same pen the tally strip and the rail already use for "worth your
attention", so the page needs no legend.

### Deviations from the plan above

1. **`?page` is implemented but the UI asks for 500 at a time** and groups
   client-side, because that is one request for any city in this database twice
   over. A "load more" button appears if a city ever exceeds it; the section
   counts read `24 of 109` whenever what is shown isn't everything.
2. **`web_status` filter accepts `prospect` / `has_site` as well as an exact
   grade.** §6 only listed `web_status`. "Prospects only" is the filter you
   actually want and it is four values, not one.
3. **Empty category sections are kept, not dropped.** A section that filters
   down to nothing shows `0 of 109` and says so. A section that vanished would
   read as data loss.
4. **`GET /api/leads` changed shape** from `{count, leads}` to
   `{total, page, per_page, leads}`, and no longer pre-filters to messageable
   leads. `checks.html` was updated to ask for `?contactable=true&per_page=40`,
   which is what it always meant — it exists to test a WhatsApp deep link, and a
   lead with no number can't answer that.
5. **No `backdrop-filter` on the drawer scrim.** Over the scrolling `<main>`,
   Chrome composited a mirrored ghost of the rows below the fold. Caught in the
   browser; a flat scrim renders correctly and costs nothing.

### Verified in the browser, not assumed

Deep link `/leads/Shillong?lead=…` opens the drawer directly with focus on its
close button · Escape closes it and returns focus to the exact row button that
opened it · Tab is trapped inside the panel · `aria-modal`, `aria-labelledby`
and `aria-expanded` all resolve · at a 320px viewport the page does not scroll
horizontally (the table and the rail scroll inside themselves) and every tap
target is ≥44px · no console errors on any route.

Also re-checked after the change: `python tests/test_roundtrip.py` passes, and
`python -m cockpit.migrate` still reports `leads untouched: 21 columns, 215 rows`.

### Open items still open

- **§10.1 deep-link scheme** and **§10.2 daily cap** — unchanged from phase A.
  Both are needed by phase D, which is the next thing to build.
- **§10.3 Gemini key** — still not set. Phase D is dead without it.
- **Runs #1–#3 are still test artifacts** (`DELETE FROM runs WHERE id <= 3`).
- **Untested by design:** a live Google Maps sweep — every run so far came from
  the locality cache.

---

## 15. Phase D — shipped 2026-08-06

**Acceptance test: passed on a sandbox copy of the database, not on your real one** —
and the distinction is the whole point, so it goes first.

| What the plan asked | What happened |
|---|---|
| Work a real day's queue end to end | Done in the browser against `sandbox.db`: build → draft → open link → ✓ Sent → Skip → outcome → next lead. 2 sent, 2 skipped, one `won` and one `negative` recorded |
| `messages`, `outreach`, `queue_items` all agree afterwards | **Yes.** `queue_items.state='sent'` = 2, `messages.direction='out'` = 2, `SUM(outreach.attempt_count)` = 2, and seven cross-table disagreement checks all return 0 |
| …on the real database | **Not done, and not mine to do.** The guardrail is "never mark sent what you didn't send." Pressing ✓ Sent 25 times without a message leaving your phone would have passed the test by lying in your records |

So: **the state machine is proven; the day's actual sending is yours.** Everything is
in place for it — `data/leads.db` currently holds a 25-lead queue for today with 7
drafts already written, nothing sent.

The sandbox is not a mock. It is the same code, the same schema and the same 215 leads,
pointed at a copy via three env vars — see deviation 3.

**Backend**

- `followups.py` — the policy tables, and nothing else. `cadence()` reads
  `followup_days: [3, 5]`, so touch 1 → +3d → touch 2 → +5d → touch 3, then the
  cold sweep. Six `Outcome` records say, in one place, what each one does to
  status / next date / CSV. Changing the cadence is editing `config.yaml`, not code.
- `outreach.py` — **the only module that writes outreach state.** `record_sent` does
  the outreach update, the `messages` insert, the draft delete and the `queue_items`
  flip in one transaction, so there is no window where the tables disagree. It refuses
  outright for `won` and `dnc`. `record_skipped` touches only `queue_items` — a skip is
  a statement about today, not about the lead.
- `queue.py` — `build()` sweeps cold leads first, then appends follow-ups (due today,
  oldest first) before new leads, never reorders, never removes. **Skipped items don't
  consume the cap**, so skipping ten does not cost you ten sends.
- Health is counted **per business, not per message**: three touches to one annoyed
  owner is one strike. Below 10 sends it says "not enough sends to judge" instead of
  showing a green light that means nothing.
- `llm.py` is now touch-aware — touch 2 is told not to repeat itself and to lead with
  the specific website problem, touch 3 is told to say plainly that it won't message
  again — and every previous message to that business is passed in so it can't.
- `api/queue.py` and five new write endpoints on `api/leads.py`, all of which are
  thin: they call `outreach.py` and translate its refusals into 409.

**Frontend** — `pages/Send.tsx`, `components/SendCard.tsx`, `components/QueueRail.tsx`,
`lib/useQueue.ts`. One lead at a time in the middle, the whole day as a ruled column on
the left. `S` sent · `K` skip · `G` regenerate · `E` edit · `←/→` move, all suppressed
while you're typing, all shown on the buttons rather than hidden in a help panel.

**Design.** Three separate acts in a deliberate order: *Open in WhatsApp* is a real
anchor, *✓ Sent* only becomes the loud button after you've opened the link, and only
that third one writes to the database. The queue rail marks state with `✓ – ·` glyphs
as well as colour, so it survives a screenshot in greyscale.

### Deviations from the plan above

1. **Outcome buttons shipped in D, not E.** §8 puts them on the Send card and the
   single-writer rule puts them in `outreach.py`; splitting them across two phases
   would have meant two writers. Reply *classification*, reply logging and the
   Replies page are untouched and remain phase E.
2. **Two endpoints beyond §6**: `GET /api/queue/cap` (so the page can explain the
   number instead of asserting it) and `DELETE /api/queue/today`, which deletes only
   rows that are not `sent` — a reset must not be able to erase a record of something
   that actually went out.
3. **`COCKPIT_DB` / `COCKPIT_DONOTCALL` / `COCKPIT_CLIENTS` env overrides**, plus
   `is_sandbox()` and a red **SANDBOX DB** badge in the header. Not in the plan. Added
   because the acceptance test demands a full send loop and the guardrails forbid
   faking one on your data. Default paths are unchanged; with no env vars set nothing
   about the app differs. Your real `data/donotcall.csv` was confirmed byte-identical
   afterwards.
4. **An unhealthy block rate returns the cap to `base` (25), not to its current
   ramped level.** §5 said "warn and stop ramping"; this is the conservative reading.
   Gated on at least 10 sends in the window so one early bad day can't trigger it.
5. **`_clean()` now rewrites typographic punctuation** — em dash, en dash, curly
   quotes, ellipsis, non-breaking space — into what a person actually types. Curly
   quotes in a WhatsApp message are the loudest tell that a machine wrote it.
6. **`/api/meta` returns the *effective* cap**, not the configured one, plus
   `cap_detail`, `db` and `sandbox`. The header strip and the Send page were otherwise
   free to disagree about what today's cap is.
7. **`LeadDrawer` stayed read-only.** It would have been easy to add a send button
   there. Two places to message from is two places for the cap to be ignored; it links
   to `/send` instead.

### Verified, not assumed

- Sandbox run reconciles: `queue_items sent 2` = `messages out 2` = `SUM(attempt_count) 2`,
  all 7 disagreement checks 0. Real DB reconciles too: 25 queued, 7 drafts, **0 sent**,
  all checks 0.
- `leads` still **21 columns, 215 rows** on both databases.
- `python tests/test_roundtrip.py` still passes; `python -m cockpit.migrate` still
  reports `leads untouched`.
- A day you never worked rolls forward intact: yesterday's 25 pending items are all 25
  of today's queue, because a lead sitting at status `queued` stays eligible.
- A scripted pass of 12 sections / ~60 assertions over the state machine — cadence
  dates, cap arithmetic, health hold, cold sweep, CSV appends, refusal on `won`/`dnc`,
  skipped-doesn't-consume-cap — all green.
- Fixed in the browser, having been wrong: ticking "send past the cap" made the whole
  banner vanish, leaving no way to undo it; and seven `size="sm"` buttons measured 36px
  against the 44px floor. At a 320px viewport the page does not scroll horizontally.

### Open items still open

- **§10.1 deep-link scheme — half answered.** Both links are built and the card offers
  the other one as a fallback, but *which* pre-fills on your phone still needs one human
  click. Whichever works, set `link_scheme` in `config.yaml`.
- **§10.2 daily cap** — running at the assumed 25 / +5 / 60. Say the word to change it.
- **Console check on the built pages was not completed** — capturing load-time messages
  needs a page reload, and the reload was declined. No errors were seen during the run
  itself; treat this as unchecked rather than clean.
- **Runs #1–#3 are still test artifacts** (`DELETE FROM runs WHERE id <= 3`).
- **Untested by design:** a live Google Maps sweep, and a real reply — that's E.

---

## 16. Phase E — shipped 2026-08-07

**Acceptance test: passed on a sandbox copy of the database**, for the same reason
phase D was: the test writes do-not-call rows and client rows, and those files
outlive every workbook.

| What the plan asked | What happened |
|---|---|
| A pasted reply stops the sequence | `POST /api/leads/{pid}/reply` sets `replied`, clears `next_followup_at`, deletes the waiting draft and takes the lead off today's list. Rebuilding the queue afterwards never offers it again, and it appears in no follow-up sweep 30 days out |
| A negative reply lands in `donotcall.csv` | Status `dnc`, one row appended through `src.store.GlobalList`, header intact, `clients.csv` untouched. Sending to that lead is then refused with a 409 |
| A WON lands in `clients.csv` | Reply logged, outcome `won` pressed, one row appended, `donotcall.csv` did not grow |
| …on the real database | **Not done, and not mine to do.** No real reply exists yet — `messages` on `data/leads.db` still holds 0 rows |

**58 of 58 storage-and-state assertions pass.** The four live-classification
assertions passed on the first run of the day and then began returning 503:
the free tier allows 20 `generate_content` requests per day for
`gemini-flash-latest` and phase D's drafting had already spent most of them.
That is the app reporting a quota, not a defect — `llm._call` retries four
times with jitter and the router turns the failure into a 503 the page shows.

**Backend**

- `outreach.record_reply()` — the single writer gains its fourth transition, and
  it is deliberately two separable acts. *Storing* the reply always happens: the
  inbound row goes into `messages`, `next_followup_at` is cleared, the waiting
  draft is deleted and any pending `queue_items` row is marked skipped, all in one
  transaction. *Applying an outcome* happens only when a label is passed, and the
  server never fills one in from a classification.
- Three of the six outcomes end a lead permanently and write a CSV the next
  scrape reads back, so a model's guess is never allowed to be the thing that
  writes one. `POST /api/replies/classify` proposes; the label that gets applied
  is the one in the request body.
- A label may not be applied to a lead already `won` or `dnc` — refused with a
  409 **before anything is written**, so the same paste succeeds with no label
  and the reply is still kept. A reply arriving after you closed a lead out is
  worth recording; it is not a reason to reopen it.
- `db.py` grew three reads — `awaiting_reply`, `followups_due`, `recent_replies`
  — and stayed write-free. `followups_due` restates the queue builder's follow-up
  predicate rather than importing it: this is a list to look at, not to work, and
  `queue.py` should not grow display concerns.
- `GET /api/replies/inbox` is the page's single boot request: awaiting, due,
  recent, and the outcome catalogue with the four labels the classifier may
  propose marked `classifier: true`. Same catalogue the Send card's buttons come
  from, so a label cannot drift from the transition it triggers.

**Frontend** — `pages/Replies.tsx`, `components/ReplyComposer.tsx`,
`lib/useReplies.ts`. Pick the business, paste what they wrote, press **Read it**
for a proposal, choose what it means, press **Log reply**. The chosen chip
carries the do-not-call ones in alarm rather than brass, and the line under them
says what pressing Log will do — including which CSV it appends — before you
press it. On the right: follow-ups due today with how many days late they are,
and every reply ever logged.

**Design.** Same three-act shape as the Send card and for the same reason: reading
is a suggestion and writes nothing, the label is a decision you make, and only the
third act touches the database. The model's pick lands in the chips as a
selection you can change or clear, never as a decision already taken.

### Deviations from the plan above

1. **The endpoint does not classify.** §6 lists one `POST /api/leads/{pid}/reply`
   for "classify + store". Splitting it means the write path has no dependency on
   Gemini at all: with no key, an exhausted quota or a 429, you pick the label
   yourself and the reply is still logged. It also removes the shape where a
   model's answer writes `donotcall.csv` without a human in between.
2. **A reply takes the lead off today's queue.** §5.3 said only that the sequence
   stops. Leaving it pending would have offered you a card whose draft is the
   next *cold* touch for a business that has just spoken to you.
3. **`GET /api/replies/inbox` instead of three endpoints.** One request, one page,
   one re-read after every write.
4. **Fixed while verifying, having been wrong:** a Gemini error is one long line
   of JSON, and its unbroken tokens dragged the whole page sideways — both the
   Replies and the Send error banners now wrap anywhere and cap their height. The
   composer card needed `min-w-0` as a grid child, or one long business name in a
   truncating row pushed `main` to 403px inside a 310px viewport.

### Verified, not assumed

- End to end in the browser against `sandbox.db`: picked a business, pasted
  *"abhi busy hoon, next month baat karte hain"*, chose **later**, logged it →
  banner reads *"now replied, back on 2026-11-05"* (today +90), the due count fell
  1 → 0, and the reply appeared at the top of the logged list as `not_now`.
- The error path was exercised for real, not simulated: the quota was exhausted,
  the page showed the provider's message, and logging the reply by hand still worked.
- At a 320px viewport (measured in a same-origin iframe, since the window would
  not resize) neither the document nor `main` scrolls horizontally. The only
  horizontal scroller is the nav rail, which owns its own.
- Console clean on a fresh load of `/replies` — this time actually checked, which
  phase D's open item says was not.
- `data/leads.db` untouched by all of it: **21 columns, 215 rows, `messages` 0 rows.**
  `python -m cockpit.migrate` still reports `leads untouched`;
  `python tests/test_roundtrip.py` still passes.

### Open items still open

- **§10.1 deep-link scheme** — still one human click away from an answer.
- **§10.2 daily cap** — still the assumed 25 / +5 / 60.
- **The Gemini free tier is 20 requests a day** on `gemini-flash-latest`. Drafting
  25 messages and reading a day's replies does not fit in it. Nothing to fix in
  code; worth knowing before an evening's work stops halfway.
- **Untested by design:** a real reply from a real business, which needs a real
  message to have gone out first.
- **Phase F (health dashboard) is next.** `Dashboard.tsx` still shows only what is
  known today.

---

## 17. Phase F — shipped 2026-08-11

**Acceptance test: passed.** `tests/test_stats.py` makes **178 assertions** and
none of them fail. Every number `stats.overview()` returns is recomputed with a
second statement, written separately and deliberately differently — correlated
subqueries where the module LEFT JOINs and GROUP BYs, plain seven-day date
ranges where it asks SQLite for the Monday of a row's week — and the two are
compared. That reconciliation runs twice: against a seven-lead fixture whose
expected numbers are literals somebody counted on paper, and against the real
`data/leads.db`, read-only.

| What the plan asked | What happened |
|---|---|
| `GET /api/stats` | One request for the whole page: totals, pipeline, per-city, this week, eight weeks, today, and the cap. Every tile is a fact about the same moment, so four requests would let them disagree by a send |
| Dashboard tiles | today · this week's positive replies (per business) · send health · the pool. Below: the pipeline, an eight-week series, city cards, the last five runs |
| The warning | Health is now real everywhere. The header dot reads amber-free below the minimum and says *"3 of 10 sends — too few to judge"*, goes jade when the rate is under the threshold, alarm when it is over |
| Excel rebuild button | One per city card. `POST /api/excel/rebuild` → `python run.py --city X --rebuild-only`, through the same runner, so it appears in the run history and streams to the same log |

**Backend**

- `stats.py` is new and reads only. Two rules hold it together. **Nothing is
  restated** — the cap, the ramp and the block+negative rate come from
  `queue.cap_for`, not from a second copy of the arithmetic, because a
  dashboard showing a different health rate than the one freezing your ramp is
  worse than no dashboard; "prospect" and "contactable" come from `db.py`'s
  fragments for the same reason. **People are counted, not messages** — every
  count that says *businesses* is a `COUNT(DISTINCT place_id)` or a row of
  `leads`, and the two that really do count messages say `sent` and mean it.
- `db.py`'s `_CONTACTABLE` and `_WEAK_IN` lost their underscores. Phase F is
  their second consumer, and two hand-written copies of "what counts as weak"
  is exactly how a dashboard starts lying.
- `followups.POSITIVE` and `followups.BAD` are new policy tuples, so the labels
  that make a good week and the labels that count against your health live
  beside the outcome table rather than inside two different queries.
  `queue.health` now reads `BAD` instead of its own literal pair.
- `runner.py` grew `rebuild(city)`. The preflight is split into three named
  checks and a rebuild runs the three that are about the machine rather than
  about a scrape: one run at a time, a city `run.py` knows, and a workbook that
  isn't open in Excel. Everything after the preflight — the row, the log file,
  the process group, the SSE stream — is `_launch`, shared with `start`.

**Frontend** — `pages/Dashboard.tsx` rewritten, plus `components/WeekBars.tsx`
and `lib/useStats.ts`. Each tile carries the sentence that defines it,
because a figure without its definition is a figure you argue with.

**Design.** The eight-week series is deliberately **two charts, not one**.
Messages sent and businesses that replied differ by an order of magnitude, and
drawing them on two y-scales in one frame would make three replies look like a
good week against thirty sends. Two frames, one scale each, weeks lined up. A
zero week is a flat rule on the baseline rather than a gap, because a missing
bar reads as missing data, and every bar is labelled with its own number — so
nothing here is carried by colour or by height alone.

### Deviations from the plan above

1. **`POST /api/excel/rebuild` lives in `api/stats.py`, not under `/api/runs`.**
   It is a dashboard action — the city cards are where you notice a workbook is
   stale — and it goes through the same registry either way.
2. **`runs.rebuild` is derived, not stored.** No migration: the flag is
   `"--rebuild-only" in argv`, computed in `_row()`. The command is the record
   of what ran, and a second column saying the same thing is a second column
   that can disagree with it.
3. **A second test file.** §9 never asked for one, but "every dashboard number
   reconciles against a hand-written SQL query" is not a thing you can check by
   looking at a page. `tests/test_stats.py` is that query, 178 times.
4. **Positive replies are counted off `messages.classified`, not
   `outreach.outcome`.** An outcome is the lead's current verdict and would
   move a business into this week the moment you changed your mind about it.
   The label on a pasted reply is dated and stays where it happened.
5. **The pipeline is a ruled list, not a stacked bar.** Seven statuses in one
   stacked bar is a rainbow, and the app already says state with a word and a
   glyph rather than with a colour.

### Verified, not assumed

- **178 of 178 assertions pass**, on the fixture and on `data/leads.db`.
- **The rebuild button, end to end and for real** (you picked Tezpur): run #15,
  `--rebuild-only`, done in one second, `63 on the call list` on the card
  matching `63 on the call list, 31 on SKIPPED` in the log. The previous
  workbook was kept at `backups/Tezpur_2026-08-11_105412.xlsx`, and
  `donotcall.csv` and `clients.csv` did **not** grow — 3 rows and 1 row before
  and after.
- **Its refusal path too, which writes nothing:** an unknown city comes back
  409 with the sentence about `config.yaml`, and an empty one is a 422.
- `python -m cockpit.migrate` still reports **leads untouched: 21 columns, 493
  rows**, after the rebuild. `python tests/test_roundtrip.py` still passes.
- Console clean on a fresh load of `/`.
- At a 320px viewport (measured in a same-origin iframe, as in phase E) neither
  the document nor `main` scrolls horizontally, and no element overflows with
  `overflow-x: visible`.
- `npm run typecheck` and `npm run build` both clean.

### Open items still open

- **§10.1 deep-link scheme** — still one human click away from an answer.
- **§10.2 daily cap** — still the assumed 25 / +5 / 60.
- **The dashboard is honest but nearly empty, and that is the finding.** 493
  leads, 3 messages ever sent, 0 replies. Every tile that needs outreach to
  exist reads zero because that is what the database says. The health rate is
  33% of three sends, which the page refuses to judge.
- **The Gemini free tier is 20 requests a day** on `gemini-flash-latest`.
- **All six phases are shipped.** There is no phase G in this plan.

---

## 18. Any city, and localities you can edit — shipped 2026-08-11

Not a phase. A change to a limit that had gone unnoticed: the cockpit could only
scrape the eight northeast cities in `config.yaml`, because the city field was a
`<select>` built from that list and `runner._known_city` refused anything else.
Adding Pune meant opening a text editor. `run.py` never had that limit — it takes
any `--city` string — so this was the UI narrowing the CLI, which is exactly
backwards from how the two are supposed to relate.

### What shipped

- **The city field is a combobox.** Type to search the list; type something the
  list doesn't have and the last row becomes `Add "<it>"`, which writes the city
  to `config.yaml` and selects it. `cockpit/api/places.py`, `CityPicker.tsx`.
- **A locality panel under it.** Add one, paste a comma-separated list of
  twenty, remove one, remove the city. `LocalityEditor.tsx`.
- **A city with no localities says so, in words** — "one city-wide search, which
  Google stops feeding at a couple of dozen per category" — because an empty
  list looks like nothing is wrong, and it is the single setting that decides
  how many businesses a scrape can find.

### Where it stores things, and why that was the hard part

`config.yaml`, the file `run.py` already reads. `run.py` takes a city's
localities from `localities:` and nowhere else, so anywhere else would have been
a list the scraper ignores. It also means a city added in the browser is one
`python run.py --city <it>` accepts a second later, with no sync step.

The cost is that the app now writes a file the user maintains by hand — one
carrying the note about Bamunimaidan not being a Tezpur locality, the pacing
knobs, the chain list. A round-trip YAML writer would have reformatted the
blocks it touched (`Tezpur:` is indented differently from its neighbours), so
`cockpit/places.py` splices lines instead: adding a city inserts one line and
changes no other byte in the file.

Then, before anything reaches disk, it parses the spliced text and compares
every top-level key against the parse of what was there before, refusing the
write unless the only things that moved are the ones the call meant to move.
A splice that would corrupt the file cannot be written; the failure mode is a
409 with a sentence in it. A timestamped copy goes to `backups/config/` first
in any case.

### Deviations from the plan above

- **§7 said config additions, not config writes.** This is the first code in the
  cockpit that writes `config.yaml`. Bounded to `cities:` and `localities:` in
  one module, proven by the test below, and recorded as a guardrail in
  `CLAUDE.md` rather than left as a thing someone discovers.
- **No reorder, no rename.** Both are a block rewrite, which is where comments
  get eaten. Add and remove only; the text editor is still there.
- **Cities and categories were symmetrical and no longer are.** Categories are
  still read-only in the UI. Nothing asked for editable categories, and the
  chip row is not a place a typo should become a Google search.
- **A locality panel, not a Places page.** It sits under the city field on
  Generate, where scrapes are started.

### Verified

- `python tests/test_places.py` — every edit diffed line by line against the
  file before it, so **only the added or removed lines differ and everything
  else is unchanged and in order**; a full add-localities-then-remove-city cycle
  restores the file **byte for byte**; the BOM survives, no CRLF is introduced,
  the Bamunimaidan note is still there, and refusals (duplicate, empty, newline
  in a name, oversized, unknown city) write nothing at all.
- **End to end in the browser, against the real `config.yaml`:** added Nagpur,
  added `Sitabuldi, Dharampeth, Sadar, Dharampeth` in one paste (three added,
  the duplicate reported and skipped), removed Sadar, removed the city. The file
  came back at sha1 `d37d4c59…`, identical to before, 5966 bytes.
- The preflight accepts a city added through the UI and still refuses one that
  was never added — checked both ways.
- `python -m cockpit.migrate` untouched; `test_roundtrip.py` and
  `test_stats.py` still pass. `npm run typecheck` and `npm run build` clean.

---

## 19. A state per city, and Gemini-seeded localities — shipped 2026-08-11

§18 opened the city field to anywhere in India. It didn't ask which state, and
that was fine right up until a second person started adding cities from the
browser: India has cities that share a name across states — Aurangabad in both
Maharashtra and Bihar, Bilaspur in both Chhattisgarh and Himachal Pradesh — and
`cities:` is a flat list. Two people adding "Aurangabad" for two different
states would have landed on one shared key, merging two different cities'
localities into one, silently. This closes that: a state is required to add a
city, and a second city with the same name is refused with a sentence naming
where the first one already is.

The second half is unrelated but landed together because it touches the same
form: a city added from the browser used to start with zero localities, which
means one city-wide search — Google's ceiling, a couple of dozen results per
category — until someone came back and filled the list in by hand. Now Gemini
gets one attempt at that list on the way in.

### What shipped

- **A state field, before the city field.** `StatePicker.tsx` — the same
  combobox shape as the city picker, minus the "add a new one" row, because
  India's states and union territories are a fixed set of 36, not something to
  type freely. Picking one filters the city picker to cities under it.
- **Adding a city now requires a state.** `add_city(city, state)` in
  `cockpit/places.py`, validated against `INDIA_STATES`. A second city with a
  name already on the list is refused and told which state the first one is
  under, rather than silently merging.
- **A starting locality list from Gemini.** `llm.suggest_localities(city,
  state)`, called by `POST /api/places` right after the city is written.
  Best-effort: no key, a bad response, or a quota miss all fall back to zero
  suggestions, never to the city not being added. The editor underneath is
  there either way — "Gemini suggested 15 localities — edit below if any are
  wrong" is the message, not a claim of certainty.
- **Cities added before this shipped keep working**, tagged `state: null`
  rather than losing anything. The Generate page shows them in a compact
  "not yet tagged" list with an inline state picker per row, `set_state()`
  underneath, so tagging one is a one-line edit instead of a re-add.

### Where it stores the state, and why that was the actual decision

The tempting shortcut was folding the state into the string already in
`cities:` — `"Aurangabad, Maharashtra"` — which would have disambiguated for
free. It was rejected because that string does three jobs in `run.py`: it's
the Google Maps search term, the `city` column written to every scraped row,
and the value `address_elsewhere`/`area_from_address` compare against every
address component to strip the city name out and leave the locality. All three
of those assume the string is the bare name exactly as it appears in a Maps
address ("Aurangabad", one comma-separated part). A compound string breaks the
third one silently — the city name stops matching, and it starts showing up as
a bogus "locality" in the data — and `run.py` can't be touched to fix that.

So `states:` is a new, separate, flat `City: State` map — `places.py`'s own
block, read by nothing outside the cockpit. `run.py` was never touched and
never will be for this: `--city Aurangabad` still means exactly what it meant
before, the collision guard runs entirely in the browser before that string is
ever typed.

Writing a third block meant extending the splice-and-prove machinery that only
ever knew about two. The verification step (parse the result, refuse unless
only `cities:`/`localities:` moved) previously worked because both those
sections always already existed in the file it was pointed at. `states:`
doesn't, the first time this runs against an older `config.yaml` — so `_prove`
now allows a *new* top-level section to appear, but only one of the three this
module owns, and `_ensure_top_block` creates it at the end of the file,
preserving the trailing newline the file had (a real bug, caught by the first
draft of the test for it: the block-creation path popped the file's trailing
blank line to find where to insert and never put it back).

### Deviations from the plan above

- **§18 said "exactly two blocks."** Now three. `states:` is additive-only and
  cockpit-only — `run.py`'s guardrail (never modified, never reads this key)
  is unchanged; only the "which blocks does `places.py` own" count moved.
- **State is a fixed list, not free text**, unlike city and locality. The
  asymmetry is deliberate: India's states are a closed, barely-changing set
  (last change 2019), and free text here would fragment one state into "UP",
  "U.P." and "Uttar Pradesh," which breaks the exact thing this feature is
  for — grouping and exact-match collision detection.
- **Gemini's suggestion is seeded, not enforced.** It runs once, on add, and
  never again automatically — re-suggesting on demand wasn't asked for and
  would have needed a "replace or merge with what's there" decision this
  didn't need to make.
- **The 9 existing cities were backfilled**, not left `state: null` — Shillong
  → Meghalaya, Guwahati → Assam, Agartala → Tripura, Imphal → Manipur, Dimapur
  → Nagaland, Aizawl → Mizoram, Itanagar → Arunachal Pradesh, Tezpur → Assam,
  Devarakonda → Telangana — via `places.set_state()`, the same function the
  UI's "tag it" control uses, so the "not yet tagged" list starts empty rather
  than showing the entire existing city list as newly broken.

### Verified

- `python tests/test_places.py` — extended: a state that isn't one of India's
  is refused; a second city under a different name is refused with a sentence
  naming the first one's state; `set_state` re-tags and is idempotent; and a
  dedicated sub-test builds a `config.yaml` with no `states:` block at all,
  adds a city to it, and checks the block gets created at the end of the file
  **with the trailing newline preserved** — the bug found while writing this.
  The existing add/remove/restore-byte-for-byte coverage from §18 all still
  passes with the state argument threaded through.
- **End to end in the browser, against the real `config.yaml`:** picked
  Maharashtra (0 cities), typed and added Nashik, watched Gemini return 15
  real Nashik neighbourhoods (Panchavati, Nashik Road, CIDCO, Mahatma Nagar,
  and eleven more — not one invented), removed Nashik through the two-step
  confirm. File came back byte-for-byte identical, trailing newline intact.
- Found and fixed live in the browser: picking a state with zero cities sets
  the city field to empty, which the page's stale-selection effect mistook for
  the selection having gone stale and stomped back to the previous default the
  moment it was picked. Split into a one-time init effect and a staleness
  effect that only fires when `city` is non-empty.
- `python -m cockpit.migrate` untouched (21 columns, 499 rows); `test_roundtrip.py`
  and `test_stats.py` still pass; `npm run typecheck` and `npm run build` clean.

---

## 20. Cleanup pass — shipped 2026-08-11

Not a feature. Six phases of shipping left residue, and none of it was
load-bearing. Nothing moved: the layout is still §3's, and `run.py` / `src/`
were not touched at all.

### The phase-1 checks page, and what it was holding up

`cockpit/checks.html` was the hand-built diagnostics page from before the React
UI existed. It was still live — served at `GET /checks`, linked from the app's
own sidebar and from the "UI not built" fallback — so it was superseded, not
orphaned. Deleting it took four edits with it:

- `cockpit/checks.html` — gone (257 lines)
- `cockpit/app.py` — the `/checks` route, the `CHECKS_PAGE` constant and `HERE`;
  the `NOT_BUILT` fallback now links only `/docs`
- `cockpit/api/meta.py` — `GET /api/status`, whose **only** caller was that page.
  Nothing is lost: `/api/meta` already returns `messageable`, `gemini_key`,
  `model`, `link_scheme` and `cap_detail`, which was every field it reported.
- `ui/src/components/Shell.tsx` — the "phase 1 checks" sidebar link

### Unreachable code

Each verified defined-once, called-zero-times across `.py`, `.ts`, `.tsx`,
`.html` and `.md` before removal:

| Removed | Was in | Why it was dead |
|---|---|---|
| `open_db()` | `outreach.py` | every caller uses `db.connect()` directly |
| `next_touch()` | `outreach.py` | touch counting happens inside `draft_for` |
| `preferred()` | `links.py` | the abandoned earlier design; `both()` returns each scheme and lets the machine decide |
| `GET /api/leads/{pid}/outcomes` | `api/leads.py` | `followups.catalogue()` reaches the UI three other ways |
| `GET /api/queue/cap` | `api/queue.py` | the page reads `cap_detail` from `/api/meta` and `cap` from `/api/stats` |
| `components/Coming.tsx` | `ui/` | stub kept for a future phase that never came; all six shipped |
| `pending()` | `ui/src/lib/useQueue.ts` | `Send.tsx` filters `state === "pending"` inline |

Follow-on narrowing: `DB_PATH`/`connect` out of `outreach.py`'s imports,
`LINK_SCHEME` out of `links.py`'s, `followups` out of `api/leads.py`'s,
`QueueItem` out of `useQueue.ts`'s. `clock` and `WEB_LABEL` kept their bodies
but lost their `export` — each has exactly one caller, in its own file.

`src/sources/base.py::LeadSource` was left alone. It is an unused `Protocol`,
but it is the written spec for the Places-API source described in that module's
docstring, and it is in `src/`.

### Housekeeping

The root cause of most of the junk was that **no `.gitignore` existed** — one
was added covering `__pycache__/`, `.pytest_cache/`, `.env`, `node_modules/`,
`*.tsbuildinfo` and `data/cache/`, with a comment block naming what is
deliberately *not* ignored and why (`cockpit/static/`, `leads.db`, `data/runs/`,
`output/`, `backups/`). `ui/.gitignore` lost its stale `dist` line — Vite writes
to `../cockpit/static`, never `ui/dist`.

Deleted: 8 `__pycache__/` dirs, `.pytest_cache/` (from a pytest run that
collected nothing — there is still no pytest), `ui/tsconfig.tsbuildinfo`, and
`output/Leads_Shillong.xlsx` (the pre-rename `Leads_<City>.xlsx` scheme; the
current `output/Shillong.xlsx` supersedes it, `run.py:previous_workbook` only
reads the legacy name when the new one is absent, and a snapshot of it survives
in `backups/`).

`pandas>=2.0` dropped from `requirements.txt` — zero occurrences of `pandas` or
`pd.` anywhere in the repo, and it was the heaviest install in the file. Excel
I/O is `xlsxwriter` (write) and `openpyxl` (read). `uvicorn` stays despite no
import; it's the console script that starts the app, now commented as such.

### Kept, on purpose

`backups/` and `data/runs/` both looked like clutter and are not. `backups/` is
the undo for a bad merge or a crashed write, and self-manages at
`KEEP = 20` per workbook stem (`src/backup.py`). `data/runs/*.log` are replayed
by `runner.log_lines()` for the run console's history.

`export_category.py` stays too. It is unreachable from any code path and ~90% of
it duplicates `run.py::rebuild()`, but it is the only implementation of "one
category to one file", and folding it into `run.py` would break the guardrail.
It is now documented in the README instead of only in a stray note.

### Documentation

`README.md` was rewritten as the map of the whole project. It previously
documented only the CLI and never mentioned that the cockpit exists. It now
opens with the two programs and one database, an annotated tree, and every
command for both halves — setup, scrape, cockpit, build, migrate, the three
tests, and the sandbox env vars. Everything below "The workbook" is the original
text, unchanged.

### Verification

`python -m cockpit.migrate` (21 columns intact), all three test scripts, the
OpenAPI route inventory (33 documented routes; `/api/status` and
`/api/queue/cap` absent), `npm run typecheck`, `npm run build`, and the app
loaded end to end in the browser.

---

## 21. Queueing from the Leads table — shipped 2026-08-13

Hand-picking the day's list was a second table on the Send page: `QueuePicker`,
a collapsible panel with its own city, web and search filters, its own tick
boxes, and its own refusal list. It was a smaller, worse Leads page sitting
underneath the Send card — you filtered twice, in two places, to look at the
same rows. So the picking moved to where the leads already are.

### What it is now

One button, in each row's **outreach** column of the Leads table. It shows the
lead's status and pressing it puts that business on today's list:

| Status | The cell | Pressing it |
|---|---|---|
| `new` | `＋ new`, dim, brass on hover | queues it — the row comes back `queued` |
| `queued`, not on today's list | `＋ queued`, brass | puts it back on today's list |
| `queued`, on today's list | `✓ on today's list`, disabled | — |
| anything else | the plain badge, as before | — |

It only ever moves one way. There is no button that takes a lead back to `new`,
because `new` means *nobody has decided anything about this yet* and that stops
being true the moment you queue one. Taking a lead off the day is still the
rail's `–` on the Send page, where the whole day is in front of you — and that
is a statement about today, not a rewind of the decision.

A lead with no phone number, or a closed one, shows the plain badge rather than
a button that would be refused a second later. Everything else is refused by
the server, in a sentence, in an alert: do-not-call, an existing client, a
number that blocked you, `won`, `dnc`.

### What changed

- `cockpit/queue.py` — `add_one()`, beside `add()`. It calls `add()` and then
  re-reads whether the lead is on today's list, which is what makes it
  idempotent: for a list of twelve, "already on today's list" is a refusal
  worth naming; for one press of one button it is the state you asked for.
  Every other rule about who must never be messaged is `add()`'s, unchanged.
- `cockpit/api/queue.py` — `POST /api/queue/items` (bulk, `place_ids` body)
  became `POST /api/queue/items/{place_id}`. The reply is that lead's outreach
  state, not the day's snapshot: the caller is one table row with one badge to
  repaint. A refusal is a 409 whose message is the sentence.
- `ui/src/components/LeadTable.tsx` — the status cell became the button above.
  Takes an `onToday` set so it can say `on today's list` instead of offering
  to add a lead twice.
- `ui/src/pages/Leads.tsx` — reads `GET /api/queue/today` once for that set,
  and re-reads it inside `refresh()`. A failure there is swallowed on purpose:
  the button still works, it just can't say a lead is already on the list, and
  the server refuses the duplicate anyway.
- `ui/src/components/QueuePicker.tsx` — deleted (329 lines). With it went
  `useQueue.add`, `useQueue.refused`, and the `QueueRefusal` type and
  `Queue.refused` field in `api.ts`; `api.queue.add` now takes one place_id.
  The empty-state copy on Send points at the Leads page instead of "below".

### Deviations from the plan above

- §11's guardrails are all intact. Nothing new writes outreach state —
  `add_one` goes through `queue.add`, which calls `outreach.mark_queued`, and
  `mark_queued` still only ever moves a lead out of `new`. `leads`, `run.py`,
  `src/` and `config.yaml` were not touched.
- The picker's one real advantage was ticking twelve rows and adding them in
  one press. That is gone: it is now twelve presses, one per row. The trade is
  deliberate — the filters, the search, the categories and the whole table are
  the Leads page's, and duplicating them to save eleven clicks is what the
  picker was.

### Verification

`POST /api/queue/items/{place_id}` exercised against a sandbox copy of
`data/leads.db` (`COCKPIT_DB` et al., real database untouched): a `new` lead
comes back `queued` with a `manual`/`pending` row in `queue_items`; a second
press is 200, not an error, and the lead appears exactly once in
`GET /api/queue/today`; `dnc`, a lead with no phone, and an unknown place_id
are each 409 with their sentence. Then `npm run typecheck`, `npm run build`,
all three test scripts, and the built bundle served from `cockpit/static`.
The rendered button was not opened in a browser — the Chrome extension isn't
connected in this session.

---

## 22. The clocks, the guards, and state-wide sweeps — shipped 2026-08-14

Three messages went out on the evening of 6 August, recorded at 01:23 on the
7th. A week later two of those leads were still sitting at the top of every
morning's queue showing "10 Aug" as their next message, 23 queue rows from that
evening were still `pending`, and the Send page was offering a second follow-up
to businesses that had already had one. None of that was one bug.

An audit of the running database found 23, in seven groups. All 23 are fixed
here. The register that named them is `scratchpad/stuck-at-10-aug.html`; the
ids below (A1, B2, …) are its.

### A · The follow-up clock

**A1 — a follow-up you never sent had no exit.** The predicate is
`next_followup_at <= today`, so a date once past matches every morning for
ever, and `sweep_cold` could not reach the lead because it required
`attempt_count >= max_touches`. A lead abandoned at touch 1 was permanently
position 1 of the queue. `outreach.sweep_cold` gained a **lapsed** arm: a
follow-up ignored for `followup_grace` days (default 7) goes `cold` with
outcome `lapsed` and its date cleared, which is what takes it out of the
predicate. `no_reply` and `lapsed` are named in `SWEPT_OUTCOMES` — nobody
presses a button for either.

**A2 — "10 Aug" read the same whether it was due tomorrow or four days ago.**
`queue.overdue_days(due, day)` is now the one definition, computed server-side
for queue items and mirrored in `lib/leads.ts::overdueDays` for the Leads
table, which shows dates for leads on no list at all. The rail, the Send card,
the Leads table and the Replies inbox all say *how late, in days*.

**A3 — nothing aged unless you opened the Send page.** `outreach.sweep` (cold +
lapsed + expiry + release) now also runs in `app.py`'s lifespan. Best-effort: a
database that can't be swept is not a reason the server won't start.

**A4 — the Replies "due" list and the Send queue never mentioned each other.**
Two separately written queries over the same rows, which is right — it keeps
`db.py` write-free — but silent. `/api/replies/inbox` now marks each due
follow-up `on_queue` / `sent_today`, and the row links to Send. One list, two
doors.

### B · The day boundary

**B1 — the midnight split.** `record_sent` and `record_skipped` scoped their
`queue_items` update to today's date while `record_reply`, `record_outcome`,
`set_archived` and `delete_lead` scoped only to `place_id`. A queue built at
23:07 and worked at 01:23 was two days as far as the first pair were concerned,
which is where the 23 stranded rows came from. Both now go through
`outreach._close_item`, which tries today's row and then the newest still-open
row on an earlier day. Rows already `sent` are never overwritten.

**B2 — the cap counted the wrong thing.** It counted queue rows flipped to
`sent`, so any send whose row didn't flip was invisible to it, and it restarted
at zero at midnight mid-sitting. `queue.sent_today` counts outbound `messages`
in the outreach day; `progress` reports it as `messages_sent`, named apart from
`sent` because they answer different questions.

**B3 — an unworked day stayed `pending` for ever.** Six days of them had built
up. `outreach.expire_stale_days` closes them out as `expired` on the next
build. The leads are not lost: they go back to `new` and the next build picks
them up on merit.

**The day itself** is now `config.work_day()`, rolling over at `day_start_hour`
(default 5) rather than at midnight, with `day_shift_sql()` as the matching
SQLite modifier. Every module that asks what day it is asks there, so the
queue, the cap, the dashboard and the send loop cannot disagree.

### C · Status residue

**C1** — `queued` was written on the way into a queue and never on the way out,
so it drifted: 44 leads claimed it while 27 were on a list.
`outreach.release_queued` returns every untouched lead on no open list to
`new`. **C2** — the same sweep is what makes the funnel true. **C3** — the Send
card shows a skip count once it reaches three; a skip is a statement about your
afternoon, and nine in a row has stopped being one.

### D · Pacing

**D1 — the ramp was granted by the calendar.** It was
`(today − your first ever message) / 7`, so three messages in August and
nothing until October handed you 60/day with no warm-up — exactly what the ramp
exists to prevent. `cap_for` now counts **distinct weeks containing an outbound
message**, minus the first, and resets to zero after `ramp_gap_days` (14) of
silence. It returns `weeks_worked`, `idle_days`, `rested` and `gap_days` so the
page can say which of those happened.

**D2 — the health rate had no time floor.** Two bad outcomes from March kept
dragging on a number meant to describe this week. `health_days` (30) bounds it.
**D3 — it read the lead's current verdict.** Changing your mind about a lead
three weeks later moved this week's rate. It now counts dated evidence: a
`negative` label on a stored reply, or an outcome dated by the row's own
`updated_at` where no reply was logged.

### E · One owner, one conversation

**E1 —** everything was keyed on `place_id`, which is a Google listing, not a
person. Google lists one business under several: 20 of the first 499 leads
share a phone number with another lead. That is three cold openers to one owner
on three different mornings, which is how a number gets reported rather than
ignored. `_PHONE_TAKEN` excludes numbers already messaged (new leads only — a
follow-up is by definition to a number you have messaged), `_PHONE_ON_LIST`
excludes numbers already on today's list, an in-build `seen_phones` set catches
two listings inside one build, and `_same_number` refuses a hand-pick **by
name** so you know which row is holding the number.

**E2 —** the CSV filter ran after a fixed `LIMIT 2000`, so excluded rows were
lost rather than replaced from below. `_candidates` now pages
(`CANDIDATE_PAGE = 500`, `MAX_SCANNED = 20_000`) until the target is filled.

### F · Getting to thousands, state by state

**F1 — a run queue, not run concurrency.** One scrape at a time is not
negotiable; being the scheduler for it never was. `runs.status` gains `queued`;
`runner.enqueue` accepts a list of cities or a state, and each run's own pump
thread starts the next when it finishes. `POST /api/runs/queue`,
`GET`/`DELETE /api/runs/queue`, `POST /api/runs/queue/resume`. The SSE `end`
frame names the run that started behind it so the page follows a sweep from one
city to the next. **Nothing auto-starts at boot** — `uvicorn --reload` restarts
on every file save, so a queue that outlived a restart waits for a button.

**F2 —** `_known_city` is case-insensitive and returns the canonical spelling,
which is what goes into argv: `run.py` takes its localities and its search term
from that exact string.

**F3 — `states:` organised the picker and nothing else.** It is now joined into
the read layer: `db.state_map`, a `state` on `db.tree` and `stats.by_city`,
`state=` on `/api/leads`, a state filter on the Leads page (it narrows the city
tabs — the page is built around one city at a time and a state is a group of
cities, not a bigger city), and "sweep all of Assam" on Generate.

**F4 —** `runs.localities_done` records which localities a run actually
searched, read off the same stdout the totals come from. A sweep that dies at
14 of 24 now says which 14.

**F5 — a coverage table.** `db.coverage` joins the localities in config.yaml,
the leads in the database and the runs that produced them: localities
configured, localities that produced a lead, leads per locality, last
*successful* sweep, and a verdict. Devarakonda's 6 leads across 1 locality and
Shillong's 219 across 24 stop looking like the same kind of thin.

### G · Smaller

**G1 —** `week()` is bounded at both ends; a row dated into the future counted
as this week for ever. **G2 —** a sent card offers "log another message" for a
correction; it is recorded and counts against the cap, but `correction=true`
means it does not consume a touch or push the follow-up date out. Kept on the
Send page rather than the Leads drawer, which stays read-only for the reason it
always was. **G3 —** `idx_queue_place` and `idx_messages_sent`.

### Deviations from the plan above

- §11's guardrails are intact. `outreach.py` is still the only writer of
  outreach state — `_close_item`, `release_queued` and `expire_stale_days` all
  live there and the routers call functions. `leads`, `run.py`, `src/` and
  `config.yaml` were not touched. Nothing auto-sends.
- The register rated **G2** "low — rare enough to leave alone". It was fixed
  anyway, but not the way it suggested: the register proposed a "log another
  message" action on the Leads drawer, and that drawer is read-only on purpose
  ("a second place to message someone from is a second place for the cap to be
  ignored"). It went on the Send card instead, under the cap's eye.
- The register's F3 fix said "a state filter on the Leads page". That was read
  as narrowing the city tabs rather than merging every city in a state into one
  table — the sections on that page are one city's categories, and flattening
  them would have been a different page.
- `stats.py` gained a `state` on `by_city` and moved to the outreach day. Both
  are read-only additions; `test_stats.py` reconciles them.
- **A fourth test script**, `tests/test_queue.py`. §11 says a phase adds its
  reconciliation or the acceptance test stops meaning anything, and none of
  A/B/D/E were dashboard numbers — they are decisions about what you are shown
  tomorrow morning. 38 checks over a temp-folder fixture whose two duplicate
  listings share a landline.

### Verification

`tests/test_queue.py` (38 checks, new), `tests/test_stats.py` (201 checks,
extended — every new figure gets a second, separately written query; the week
and the health window are recomputed in Python from raw timestamps so the
outreach-day rule is reconciled by a different mechanism rather than by the
same SQL), `tests/test_roundtrip.py` and `tests/test_places.py` all pass.
`npm run typecheck` and `npm run build` clean.

The run queue was exercised end to end against a sandbox copy of the real
database with a stand-in command in place of `run.py`: three cities enqueued,
worked one after another unattended, canonical spellings resolved from
lowercase input, localities parsed off stdout, and cancelling both a single
queued run and the whole queue. `sweep`, `cap_for`, `build`, `coverage`, the
state filter and the correction path were all run against that copy;
`python -m cockpit.migrate` then reported `leads` untouched at 21 columns and
499 rows against the real one.

The two leads that started this now report `overdue 4d` on the Send rail, on
the Send card and in the Replies inbox, which says `on today's send list: True`
for both — and they lapse on 17 August if they are still being ignored. Not
opened in a browser; the Chrome extension isn't connected in this session.

## 23. WhatsApp Web as the send target — shipped 2026-08-14

Sending happens in WhatsApp Business Web, in the same Chrome the cockpit is
open in, so **Open in WhatsApp** now opens `https://web.whatsapp.com/send` in
another tab instead of handing off to the desktop app.

A third scheme, not a replacement. `links.py` builds all three and the Send
card shows the other two underneath, exactly as it did with two — §11's rule
that the machine decides which one pre-fills the box is unchanged, only the
default moved.

- `cockpit/links.py` — `whatsapp_web()`, and `both()` became `all_schemes()`
  because a function called `both` returning three things is a lie. Its one
  caller is `api/leads.py`.
- `cockpit/config.py` — `LINK_SCHEME` defaults to `web`; `config.yaml`'s
  `cockpit.link_scheme` says `web`. Still overridable by `COCKPIT_LINK_SCHEME`
  and still `whatsapp` / `wa.me` if the desktop app is ever the target again.
  `api/queue.py` stopped repeating `"whatsapp"` as its own fallback and reads
  `LINK_SCHEME`.
- `SendCard.tsx` — the primary link is keyed off `link_scheme` against the
  full set rather than a `=== "wa.me"` ternary, an unrecognised scheme falls
  back to `web`, and an `https` target gets `target="_blank"` with
  `rel="noreferrer noopener"`. That last part is the point: the cockpit holds
  your queue and the Sent button, and navigating it away to WhatsApp would
  lose the sitting. `whatsapp://` deliberately does **not** get a new tab —
  it hands off to the app and would leave a blank one behind.
- The link is still just a link. Nothing auto-sends, nothing is marked sent
  that you didn't send, and opening the tab records nothing.

### Verification

`/api/queue/today` reports `link_scheme: web` and
`POST /api/leads/{place_id}/links` returns all three schemes for a real lead,
both read-only against `data/leads.db`. `npm run build` (tsc included) clean.
Confirmed in Chrome on 2026-08-15, from both `127.0.0.1:8000` and the Vite dev
server: the button opens a new tab, the tab title comes back **WhatsApp
Business** (so it uses the account already linked in that browser, not
personal), the chat opens on the lead's number, and the whole draft is in the
message box with the byfrontage.com preview expanded. Nothing was sent and no
outreach state changed.

One follow-up came out of that session. "Nothing happens" was reported and the
cause was a tab still running the pre-change bundle, where the button was a
`whatsapp://` link and no WhatsApp Desktop was installed — a dead click with no
error, no tab and no dialog. The button now explains its own disabled state
(`SendCard.tsx`): "Write a message first." when the box is empty, "No link yet
— this lead has no usable phone number, or the server didn't answer." when it
isn't. A dead control that says nothing is a bug report.

---

## 24. Running it without a terminal — shipped 2026-08-15

The complaint was two terminals every time, and the first half of the answer is
that there was only ever one: `npm run dev` is for editing the UI, not for
running the app. `npm run build` puts the frontend in `cockpit/static/` and
`app.py` serves it, so production has always been one process on one port.

The second half is a container, so it starts by itself and can be handed to
someone else. `Dockerfile`, `docker-compose.yml`, `docker/entrypoint.sh`,
`.dockerignore`, and `DEPLOY.md` for the whole thing including Oracle Cloud.

- **One image, not two services.** `runner.py` spawns `run.py` as a
  subprocess, so Chromium has to live in the same image as the API. Built from
  `python:3.11-slim` rather than the official Playwright image so the browser
  always matches the pinned `playwright` in `requirements.txt`, and so the same
  recipe builds on arm64 (Oracle Ampere) as on x86.
- **The checkout is bind-mounted at `/app`.** Not a nicety: `places.py` writes
  `config.yaml` through `os.replace()`, which fails across a single-file mount;
  `runner.py` shells out in that directory; and `output/*.xlsx` is a file you
  open in Excel, so the roundtrip needs it to be a real file on a real disk.
  The image is the runtime, the host holds the state.
- **`TZ=Asia/Kolkata`, set in the image and again in compose.** A container
  defaults to UTC and `config.work_day()` rolls over at 5am local — on UTC
  every evening's sitting is cut in half and the cap resets mid-session. This
  is §22's "one definition of today" arriving in a new way.
- **Non-root, `ipc: host`, `seccomp:unconfined`.** Chromium refuses to run as
  root without `--no-sandbox`, and `src/` is not ours to change, so the
  container runs as UID 1000 and gets the namespaces and the `/dev/shm` the
  sandbox actually needs.
- The entrypoint creates `data/runs`, `data/cache`, `output`, `backups/config`,
  restores the UI baked into the image if `cockpit/static/` is empty, and runs
  `python -m cockpit.migrate`. So a machine that has never had Node or Python
  on it still serves the built app against a correctly shaped database.

### Verification

Image builds (1.96 GB) and runs on x86. Inside it: local time reports IST, and
`chromium.launch(headless=True, channel="chromium")` — the exact call
`maps_scraper._launch` makes — returns 151.0.7922.34 as a non-root user. A
container against **sandbox copies** of the database and both CSVs (never the
real ones) printed `leads untouched: 21 columns, 499 rows`, served `/` at 200,
answered `/api/meta` with `sandbox: true, gemini_key: true` and
`/api/queue/today` with `link_scheme: web`, and `python run.py --help` works
inside it. Container and copies removed afterwards; `data/leads.db` unchanged.

**Not verified: the arm64 build.** Same recipe, but it has not been built on an
Ampere instance. `DEPLOY.md` says so where it recommends the shape.

**Not attempted: authentication.** The cockpit still has no login, which is
fine on `localhost` and is the reason `DEPLOY.md` recommends Tailscale over a
public port. Anything on a public address needs a reverse proxy with auth and
TLS in front of it first.

## 25. Importing a researched state — shipped 2026-08-15

Picking which city to work was the last thing still done entirely by hand, and
the city field added them one at a time. That shape is right for the city you
thought of this morning and wrong for a state researched in a batch: fifty
cities and a thousand localities is two hundred clicks, and the clicks that
don't get made are the localities — which is the setting that decides whether
a scrape finds twenty businesses or two hundred.

So a state arrives as a file. `CITY_RESEARCH_PROMPT.md` is the prompt that
produces one (one state per run, ranked best-first, 12–20 commercial
localities per city, in `config.yaml`'s own shape), and the Generate page
loads it.

- **`places.py` is still the only writer.** `import_places` is one more
  operation through the same `_edit` — splice, prove, write — not a second
  path into the file. The whole file is **one** splice, one backup and one
  `_prove`. Two hundred small writes would mean two hundred backups and, on a
  failure two thirds through, a half-imported file with nothing but the city
  list to say where it stopped.
- **Preview is not optional.** `plan_import` runs the same planner and writes
  nothing; the page checks every file before offering the button. A hundred
  cities is far too many to audit after the fact, so you approve a count you
  can actually read. The write recomputes the plan inside the lock, because a
  preview can be minutes old.
- **The config wins over the file.** A city already listed is never re-added
  and never re-stated — it keeps the state and the localities it has, and only
  gains localities it hasn't got. The file is a proposal; what you edited by
  hand since is the truth.
- **A bad line costs itself, not the import.** A name with a character
  `run.py` can't put in a search query, a city listed twice, a city with no
  `states:` entry: each is a line in the report with the sentence saying why,
  and the other ninety-something cities still import.
- `_splice_localities` was factored out of `add_localities` so the import and
  the one-city editor put a locality line in exactly the same place.
- Gemini is deliberately **not** called on import, unlike `add_city`. The file
  arrives with its localities researched; a hundred suggestion calls would be
  a hundred chances to replace better ones with worse.
- Caps at 500 cities and 400 localities per city — a file past that is a paste
  accident, not a state.

### Deviations from the plan above

- The panel sits with **coverage**, not with the run form. Both answer "where
  am I working" — one by saying what is thin, the other by adding somewhere
  new — and a permanent second card above the console would push the run
  controls down for something you do once a state.
- Not built: an `import_places.py` CLI. It was the plan when the file was
  going to be loaded from a terminal; once the panel existed it would have
  been a second entry point to the same function for no one.

### Verification

`tests/test_places.py` grew a `bulk_import()` section: a mixed file (two new
cities, one already listed under another state, one new city with no
localities, and four lines that have to be refused) against a copy of the real
`config.yaml`. It checks that the preview writes nothing, that the write does
what the preview said, that **no line of the original is removed or
rewritten**, that every other top-level key parses identically, that the
existing city keeps its state and gains only its new locality, that
`run.py`'s own `localities_for` reads the result back, and that re-importing
the same file is a refusal that writes nothing. All four test scripts pass.

Live through the API on a spare port: a dry run returned the plan, a file that
isn't a config returned 409 with a sentence, and `config.yaml` was
byte-identical (same md5) before and after.

**Then for real, with the first researched file.** `meghalaya.yaml` — 14
cities, 67 localities — chosen through the page's own file picker and
imported by pressing the button. 13 cities added, 55 localities written,
Shillong extended from 24 to 32 (the file's other 12 were already there and
were skipped). Against the backup the write took automatically: **no line
removed or rewritten**, 257 → 364 lines, all 8 other top-level keys
parse-identical, all 44 comments intact, and `run.py`'s `localities_for`
reads Tura, Cherrapunji and Mawkyrwat back. The container was rebuilt
(`docker compose up -d --build`) and reports the same 22 cities and the new
endpoint; all four tests pass inside it and on the host.

### One thing this broke, and the fix

`test_places.py` failed on the next run: it seeds from the real
`config.yaml` and then adds `Mawkhar` to Shillong, which the Meghalaya file
had just made a real locality. The fixture was written when the config held
nine cities and would keep breaking as states are imported — the failure
reads like a bug in `places.py` rather than a stale name in a test.

So the fixture no longer names a real place. `CITY`/`AREA1..3` are `Zzz`-
prefixed names the config cannot hold, and anything that has to be real —
the city that stands for "already listed, with localities" — is read out of
the file at runtime. This also removes a bomb that was waiting for the
Maharashtra import: the old fixture called `add_city("Pune")`, which would
have started failing as a duplicate the day that state was loaded.

---

## 26. The message is the pitch you actually send — shipped 2026-08-24

The generator was writing a different message from the one that works. The
one that works is four blocks and no persuasion:

    Hi,

    I reviewed your business and noticed you have 4.6 rating and 182 Google
    reviews, but no own website to showcase your work and build trust online.

    So, I've already built a website for your business. You can view it
    completely free - there's no charge to see it.

    Interested? Just reply "Yes" and I'll send it over.

    Akhil
    Frontage
    byfrontage.com

Two things changed underneath that. The **offer** is no longer "here is what
you're losing, shall we talk" — the site already exists and looking at it is
free, so the ask is one word instead of a conversation. And the **proof is
numeric**: "great Google reviews and ratings" is a sentence fifty owners got
this week, so `llm._reputation` builds "4.6 rating and 182 Google reviews"
out of the row and the prompt requires both digits. A row with neither is
told to drop the claim rather than reach for an adjective.

- `cockpit/llm.py` — `_system` is the four blocks, in order, with the old
  hello/cost/why/question shape gone. New `_reputation()` (the digits) and
  `_gap()` + `GAPS` (one short clause per web status: no site of their own,
  a social page that isn't theirs, a free builder, a site that isn't
  loading, a site that isn't safe on a phone). The prompt carries both, plus
  the PITCH-sheet angle demoted to *background on that gap* — it still comes
  from `config.yaml`'s `pitches:` override, it just no longer sets the shape.
  Body length 45–90 words → 40–80.
- `TOUCH_BRIEF` follows the same shape now. Touch 2 keeps the four blocks but
  opens by acknowledging the earlier message and leads with the specific
  website problem; touch 3 is three blocks — hello, the site is still there,
  I won't message again — and is explicitly excused from the numbers, which
  they have read twice by then.
- `cockpit/config.py` — the sign-off is three lines, `sender_name` /
  `agency_name` / `agency_site`, not "Team byfrontage.com" plus a URL. New
  `agency_name` default ("Frontage"), new `brand` key on `sender()`. The last
  line is the bare domain: WhatsApp links it either way and nobody types
  "https://" under their own name. `sender()["url"]` still exists for the UI.
- `_strip_signoff` now also eats a line that is just the studio's name, since
  the model can sign with "Frontage" as easily as with "Akhil".
- `Send.tsx` says "Every message ends Akhil · Frontage · byfrontage.com"
  instead of naming the introduction, which no longer exists — block 1 is
  "Hi," and nothing else. `Sender` in `api.ts` gained `brand` and a note that
  `signoff` is newline-separated.

Nothing about when a message is offered changed: no touch, cadence, cap,
eligibility or write path was touched, and §11's rules are all intact.

### Verification

Generated live against Gemini for one lead with a real rating and review
count (4.6, 182), twice each in English and Hinglish. Every message opened
"Hi,", carried both numbers as digits, named the gap, offered the
already-built site free of charge, asked for "Yes", and ended with the
three-line sign-off exactly once - the model's own "Thanks, Akhil / Frontage /
https://byfrontage.com" was stripped, as it is supposed to be.

**Hindi, touch 2 and touch 3 were not generated live**: the free tier's 20
requests a day for `gemini-3.7-flash` ran out mid-run. Those three were
verified only as far as the prompt - `_call` stubbed, prompt printed - which
shows the right brief and the right numbers reaching the model but says
nothing about what comes back. Worth re-running tomorrow. A row with no
rating and no review count was checked the same way and does drop the claim
rather than reach for an adjective. `npm run typecheck` clean.

`tests/test_stats.py` fails on this date for a reason that predates this
change and has nothing to do with it: its fixture dates the sample messages
to `monday` and then asserts `messages_sent == 0` "because they are earlier
in the week", which is false whenever the suite is run *on* a Monday.
2026-08-24 is a Monday. The other three scripts pass.

## 27. The phone — shipped 2026-08-26

The cockpit could count messages and nothing else, and messages are not what
gets worked first. An afternoon spent reading forty numbers out loud was, to
this database, an afternoon in which nothing happened — no record that the
call was made, no way to tell a business you had already rung from one you
hadn't, and a dashboard whose headline number was blank on the days the work
actually got done.

So there is a call ledger now, and the dashboard leads with it.

**Four dispositions, because a cold call to a local business has four
endings.** `callback` (they asked you to ring back — needs a date, that being
the entire difference between a callback and a note saying they were busy),
`permission` (they said yes to WhatsApp — this is the *interested* column),
`not_picked` (rang out, busy, switched off), `not_interested`.

Three rules hold it up, and each one is a case in `tests/test_calls.py`.

- **A dial is a dial.** Every disposition counts as one, `not_picked`
  included. Most calls are not picked up; a tally that quietly dropped them
  would report a busy afternoon as an empty one, which is the exact number
  the table exists to produce. `dials` is therefore the only figure on the
  dashboard that counts an *event* rather than a person — ringing one owner
  three times is three dials, and everything under `pool` still counts
  businesses.
- **The newest row is the lead's call state.** Nothing is ever updated in
  place: a press is an INSERT, and the fix for a mis-click is `undo`, which
  deletes exactly one row. That is what makes "how many dials today" a
  `COUNT(*)` you could check by hand, and what makes the history a history
  rather than a field overwritten four times. Ties on the clock break by
  `MAX(id)` — two calls logged in the same second is a real case and the
  fixture writes it deliberately.
- **`not_interested` crosses the lead out; it deletes nothing.** The row
  stays in `leads`, the table draws it struck through and dimmed, and the
  WhatsApp queue stops offering it — both in `_ELIGIBLE` and, by name, in
  `_why_not`, so a hand-pick from the Leads table is refused with a sentence
  rather than silently bypassing it. What it deliberately does **not** do is
  write `donotcall.csv` or move the outreach status: both of those outlive
  this database, one of them is read back by every future scrape, and neither
  is what "cross it out" asks for. `delete` is still the button for that and
  it still asks first.

### What shipped

- `cockpit/migrate.py` — the `calls` table (id, place_id, day, outcome,
  callback_at, note, created_at) and three indexes. `day` is the **outreach**
  day, so an evening that runs past midnight is one afternoon's tally.
- `cockpit/calls.py` — new, and the only writer of that table. The
  disposition table, `log` / `undo`, the newest-call joins (`LATEST_JOIN`,
  `LATEST_COLS`, `CROSSED_SQL`) that `db.py`, `queue.py` and `stats.py` all
  read rather than rewriting, and the counting: `tally`, `day_tally`, `daily`,
  `due`, `scheduled`. Outreach state is still `outreach.py`'s alone — nothing
  here touches it.
- `cockpit/db.py` — the newest call is joined onto `search` and `detail`, so
  every row the Leads table draws knows what the phone last said. New `call`
  filter: `uncalled` (the list you actually work down), `due`, `called`, or
  any one disposition. `due` compares against `work_day()`, not
  `date('now')`, so it cannot disagree with the dashboard by four hours.
- `cockpit/queue.py` — one clause on `_ELIGIBLE` and one branch in
  `_why_not`, both reading `calls.CROSSED_SQL` / `calls.state`. No clock, cap,
  cadence or ordering rule was touched.
- `cockpit/stats.py` — `calling()` and `call_pool()`, restating nothing:
  every figure is `calls.tally` or `calls.daily`, which are one GROUP BY
  apiece. `overview()` gained a `calls` block.
- `cockpit/api/calls.py` — `GET /catalogue`, `GET /today`, `GET /due`,
  `GET /{place_id}`, `POST /{place_id}`, `POST /{place_id}/undo`.
- UI — `lib/calls.ts` (the vocabulary), `CallBar.tsx` (the four buttons plus
  undo, in the row and in the drawer; `callback` opens a time field defaulted
  to an hour from now), `DayBars.tsx`, `CallbacksDue.tsx`. `LeadTable` gained
  a `call` column and strikes a crossed lead through; `maps` and `search`
  moved under the name to pay for the width, and the phone became a real
  `tel:` link. `LeadDrawer` gained a calls section with a note field and the
  full dial history, and is no longer read-only. `Dashboard` leads with five
  call tiles — dials, interested, callbacks, not picked, not interested — a
  fortnight of stacked daily bars, and the callbacks-due panel; the WhatsApp
  numbers keep their own section below under a `whatsapp` heading.

### Deviations from the plan above

- **The dashboard did not stop counting messages.** The ask was to track
  calls "rather than" sends, and calls are now the top of the page — but the
  send cap, the health rate and the eight-week message chart are what the
  send loop is *enforced against*, and `tests/test_stats.py` reconciles all
  of them. Deleting the tiles would not have deleted the machinery, only the
  view of it. They moved down under a heading instead.
- **`not_interested` writes no CSV.** Arguably it should — a business that
  said no on the phone is a business no future scrape should surface. It is
  not done because appending to `donotcall.csv` is a write that outlives this
  database and reaches the lead generator, and the request was to cross the
  lead out, not to remove it. The `delete` button already does the permanent
  version, with a confirmation. Worth revisiting as a second, explicit
  button on the drawer if the crossed-out list gets long.
- **A callback does not touch `next_followup_at`.** Keeping it out of
  `outreach` means the WhatsApp cadence and the callback list are separate
  promises that cannot corrupt each other, which §22 is a long argument for.
  The cost is that a callback shows up on the dashboard panel and in the
  `call=due` filter, but never in the Send queue. That is the right split as
  long as calling and messaging stay two channels.
- **The `note` field is drawer-only.** A table row has no width for it and
  nobody types a note mid-scroll. It rides along with the next press.

### Verification

`tests/test_calls.py` is new — 40 checks, all passing, covering each of the
three rules above plus the outreach day, the fourteen-day series and every
refusal (`callback` with no date, an unreadable date, an unknown disposition,
a call against a lead that doesn't exist, `undo` past the end).
`tests/test_stats.py` gained five dials to its fixture, fourteen new literal
checks and a full second-route reconciliation of every call figure — it
passes against the fixture *and* against the live `data/leads.db`. The other
three scripts pass unchanged.

The HTTP surface was driven end to end against a **copy** of `leads.db` via
`TestClient` — log, refuse, cross out, watch the WhatsApp queue refuse the
same lead by name, undo three times, watch it become eligible again. Nothing
was written to the real database: it still reports 719 leads, 22 columns and
0 call rows. `npm run typecheck` and `npm run build` are clean.

---

## 28. The day's dial target — shipped 2026-08-26

The header strip counted `0/35 sent today`. That number belonged to the
phase-D world where WhatsApp was the only channel: the 35 is `daily_cap`
after the ramp and the health hold, it is enforced by the send loop, and it
is not what the day is actually spent doing. What the day is spent doing is
dialling, so that is what the header counts now — against a target you pick
rather than a ceiling picked for you.

**A target is the opposite of a cap.** `daily_cap` is computed, enforced, and
refuses to be crossed. `dial_target` is typed, checked by nothing, stopped at
by nothing, and beating it is a good afternoon rather than an error. The two
numbers are never mixed: the cap still lives on the Send page and in the
`whatsapp` section of the dashboard, where it is what the throttle is
enforced against.

**Per day, not one setting.** A Saturday afternoon and a Tuesday after work
are not the same afternoon, and a target you cannot move is one you start
ignoring. `call_targets` holds one row per outreach day. A day nobody set a
target for writes no row at all and falls back to the `dial_target` knob in
`config.yaml` — which means "use the default" *deletes* the row rather than
writing 40 into it, so editing the knob later still moves every day that
never disagreed with it.

### What shipped

- `call_targets (day PRIMARY KEY, target, updated_at)` in `cockpit/migrate.py`,
  and `dial_target: 40` in `COCKPIT_DEFAULTS`.
- `calls.py` owns it, the same way it owns `calls`: `default_target`,
  `target_for`, `set_target`, `clear_target`, bounds of 1–500, and a
  `_clean_day` that refuses a date it cannot read. `target_for` returns
  `dials`, `left` (floored at zero — two over is not minus two to go), `hit`,
  and `source`, which is what lets the UI show a target you chose differently
  from one it assumed.
- `GET`/`PUT`/`DELETE /api/calls/target`, declared before `/{place_id}` like
  the other fixed paths. `/api/calls/today`, `/api/stats` and `/api/meta` all
  carry the same object, so no two panels can disagree about it.
- `TargetControl` — presets, a typed number, and "use the default". Used
  twice: in the header, and on the dashboard's *dials today* tile.
- The header now reads `12/40 dials today`, jade and `· target hit` once it
  is met — in words as well as colour, like every other state in this app.

### Deviations from the plan above

- **The WhatsApp count was not deleted, only moved out of the header.** Sent,
  cap, health and the eight-week chart are still on the dashboard under
  `whatsapp`, and still on the Send page. The cap is what the send loop is
  enforced against; hiding it would hide the machinery, not remove it.
- **Pressing a call button reloads `/api/meta`.** `CallBar` calls
  `useMeta().reload()` on top of its own `onChanged`. A tally that only
  catches up on a page change is a tally you stop believing, and the header
  is now the number you watch all afternoon.
- **The dashboard re-reads when the header's target moves.** An effect keyed
  on `meta.dials_today.target`, skipping the mount. Found by testing: setting
  the target from the header left the tile showing the old one, two panels
  contradicting each other on the same screen.
- **The target control sits *before* the strip, not after it.** The strip is
  exactly as wide as the target is long, so a control on its right jumps
  sideways the moment you change the number — away from the mouse that just
  pressed it.
- **The panel is portalled to `<body>` and placed against the viewport.** The
  header has `backdrop-filter` on it, which makes it the containing block for
  anything `fixed` inside it; and at 320px a 264px panel hanging off a
  trigger a third of the way across runs off the right edge, which is a page
  that scrolls sideways. Clamped, it cannot.
- **`TallyStrip` draws a bar above 60.** One tick per unit stops fitting and
  stops being countable; 60 is the ramp ceiling, so nothing the send loop can
  produce ever crosses it — only a dial target you typed. The `aria-label` is
  the same either way, so the fallback loses the drawing and not the fact.
  The strip is also hidden below `sm`.

### Verification

`tests/test_calls.py` gained `test_the_target` — the knob fallback writing no
row, the upsert staying one row, yesterday and today keeping separate
targets, `left` flooring at zero, **logging past the target being allowed**,
four refusals, and "use the default" deleting rather than writing.
`tests/test_stats.py` reconciles the new figure the way §F requires: the
fixture sets today to 25 with literal expectations, and the reconciliation
recomputes target/source/dials/left/hit from `call_targets` with separately
written statements, plus a day 400 days back that must fall back to the knob
and stay unwritten. All five scripts pass. The HTTP surface was driven end to
end against a **copy** — set, refuse a zero, watch 13 dials beat a target of
12, `DELETE` back to the knob, and check `/catalogue` and `/{place_id}` still
route. `npm run typecheck` and `npm run build` are clean.


## 29. The pinned note, and dialling per city — shipped 2026-09-01

Two things asked for together, and they turn out to be the same complaint
said twice: the ledger records *what happened* on a call and nothing else, so
anything you know about a business that isn't one of four dispositions had
nowhere to live, and anything you'd done in a *place* was buried inside one
national total.

### The pinned note

The four dispositions stay four. A picker with eleven options on it is a
picker you stop reading, and the three or four extra outcomes anybody could
name — wrong number, shop shut down, owner out of station, ring the son
instead — are not forks in what you do next. They are sentences. So they get
a sentence.

`lead_notes`: one row per lead, `place_id` primary key, written by
`cockpit/notes.py` and nothing else.

- **It is not history, and that is the whole distinction.** `calls.note` is
  stuck to the dial it was typed on — "rang 3x, shutter down" is true of that
  Tuesday and of no other day, and the thread in the drawer reads like a log
  because it is one. The pinned note is the standing fact: who the owner is,
  which number actually reaches them, when they pick up. It survives every
  call.
- **Edited in place.** An upsert, one row, no revisions. A note with four
  versions stacked in it is a note nobody reads.
- **Clearing deletes the row.** Whitespace-only is a clear, not a note made
  of spaces — otherwise the Leads table keeps showing a marker against a
  business whose note you rubbed out last week.
- **It writes nothing else.** No status, no queue row, no ledger row, no CSV.
  That is what makes it safe to type anything into, and `test_calls.py`
  asserts all four of those stay at zero across a save.
- **It rides on the row, not behind a request.** `notes.JOIN`/`notes.COLS`
  are spliced into `db.search`, `db.detail` and `calls.due` the way
  `calls.LATEST_JOIN` already was. The whole reason you wrote "ring after
  4pm" is to read it *before* dialling, and one that only appears after a
  click is one you dial straight past — so it renders in brass under the
  business name in the Leads table, clamped to two lines, and on the
  callbacks-due card above the buttons rather than below them.
- **Its own router.** `/api/notes/{place_id}` GET/PUT/DELETE. Not three more
  endpoints on `leads.py`, whose every write path goes through `outreach.py`
  — keeping it separate is how "a note changes nothing" stays true.

2000 characters, enforced in `notes.py` because the router is not allowed a
second opinion about what a note is.

### Cold calls by city

`calls.by_city` — the phone's answer to `stats.by_city`, on the dashboard
under the phone tiles and above `whatsapp`, one card per city.

**Two statements, joined in Python, and they count different things.** The
dial columns count calls: ring one shop three times and that is three, the
same as everywhere else the word appears. The pool columns count businesses,
so `left` is numbers you have not tried rather than calls you have not made.
Merging them into one query needs a DISTINCT on one half and not the other,
which is precisely the statement nobody can check by hand. The card puts a
rule between the two halves for the same reason: run them together and you
invite somebody to subtract one from the other.

Grouped by the lead's city — there is no city column on a `calls` row and
there should not be one, because that is a second copy of a fact `leads`
already holds. A city nobody has rung is listed at zero rather than omitted:
missing reads as "no leads here", which is the opposite of "this is the one
to start on".

### Deviations from the plan above

- **`left` is a link, not a figure.** It is the only number on the card that
  is also an instruction — it opens that city's uncalled leads, which is the
  list you work down.
- **`today` is per city.** Once three cities are open at once, "did the
  afternoon happen" stops being answerable by a single total.
- **`LeadDrawer` gained an `onChanged` prop.** The drawer writes two things
  now and both show on the row behind it; without it the note you just typed
  appeared in the panel and not on the line you typed it for, which reads as
  a save that did not take. The call bar in the drawer was routed through the
  same callback, which fixes the same latent gap for a dial logged there.
- **A pre-existing date bug in `test_stats.py` was fixed on the way past.**
  The fixture pins its three in-week sends to monday and monday+1, so the
  hardcoded `messages_sent: 0` was only true Wednesday to Sunday and turned
  the suite red on Mondays and Tuesdays for reasons unrelated to the code
  under it. It is now computed from those offsets.

### Verification

`tests/test_calls.py` gained `test_the_pinned_note` — the note reaching all
three reads (table, drawer, callbacks-due) and no other lead's row, editing
replacing rather than stacking, a callback carrying *both* notes, whitespace
clearing the row rather than blanking it, both refusals writing nothing, and
a note exactly at the limit being allowed. And `test_by_city`, on its own
three-city fixture, because every other test in that file asserts on exactly
who is eligible: dials counting calls while `called` counts businesses, a
call dated to another day counting as a dial but not as today's, a city
nobody rang reading as zero, and every column summing to `calls.tally` and
`stats.call_pool`.

`tests/test_stats.py` reconciles the breakdown the way §F requires — every
per-city figure recomputed with a separately written statement against the
real `data/leads.db`, then all ten columns summed against the tiles above
them. All five scripts pass. The HTTP surface was driven end to end against a
**copy**: PUT/GET/DELETE, a 409 for a note over the limit and for a lead that
does not exist, and `stats.calls.cities` summing to `total` and `pool`. Both
pages were then worked in the browser against that same copy — the note typed
in the drawer appearing on the row without a reload, and the eight city cards
rendering. `npm run typecheck` and `npm run build` are clean.
