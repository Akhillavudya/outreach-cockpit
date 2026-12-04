# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Two programs sharing one SQLite database.

1. **The lead generator** (`run.py` + `src/`) — a CLI that scrapes Google Maps for
   local businesses, grades their web presence, upserts into `data/leads.db`, and
   writes an Excel call sheet per city. Documented in `README.md`.
2. **The Outreach Cockpit** (`cockpit/` + `ui/`) — a FastAPI + React app that reads
   the same database, generates Hinglish WhatsApp messages with Gemini, and runs a
   capped daily send queue. Its plan and phase-by-phase shipping record is `PLAN.md`
   (§11 holds the guardrails; §12–17 record what actually shipped and how it deviated).

The cockpit shells out to `run.py`. It never imports it.

## Commands

Run everything from the repo root.

```bash
# Backend (serves the API and the built UI from one origin)
uvicorn cockpit.app:app --reload

# Frontend dev server on :5173, proxying /api to :8000
cd ui && npm run dev

# Build the UI — writes straight into cockpit/static/, so this is the whole
# deploy step. Runs tsc first; a type error fails the build.
cd ui && npm run build
cd ui && npm run typecheck      # types only, no emit

# The whole app in a container, starting itself on boot. One service, because
# the app is one process — the scraper is a subprocess of it, not a second
# service. Your checkout is bind-mounted at /app; the image is only the
# runtime. `git pull && docker compose restart` is a code update; --build is
# only for requirements.txt or the UI. Full notes, including Oracle Cloud and
# why the container must not run on UTC, are in DEPLOY.md.
docker compose up -d --build
docker compose logs -f

# Schema. Idempotent — safe to run any time, and it prints proof that the
# `leads` table still has its 22 columns afterwards, and how many rows.
python -m cockpit.migrate
python -m cockpit.inspect_db    # dump the schema

# The five tests. No pytest runner, no test discovery — they are scripts.
python tests/test_roundtrip.py
python tests/test_stats.py
python tests/test_places.py
python tests/test_queue.py
python tests/test_calls.py
```

There is no linter and no formatter configured. Five test scripts, one per
thing that would be invisible if it broke:

- `test_roundtrip.py` — re-running the generator never destroys the columns you
  own in the workbook. Temp folder, fake data, no network.
- `test_stats.py` — every number `cockpit/stats.py` produces matches a second,
  separately written query. Runs against a seven-lead fixture whose expected
  values are literals, then repeats the reconciliation against the real
  `data/leads.db` read-only. Phase F's acceptance test.
- `test_places.py` — editing `cities:`/`localities:`/`states:` from the browser
  never costs you the rest of `config.yaml`. Each edit is diffed line by line
  against what was there, and a full add-then-remove cycle has to restore the
  file byte for byte. Also covers the `states:` block being created from
  nothing on a file that predates it, and the bulk import of a researched
  state file — preview writes nothing, the write removes and rewrites no
  existing line, a city already listed keeps what it has. Runs against a copy
  in a temp folder.
- `test_calls.py` — the cold-call ledger's three rules: a dial is a dial
  (`not_picked` counts, and most calls are), the newest row is the lead's
  call state (ties on the clock break by `MAX(id)` — two calls in one second
  is a real case), and "not interested" crosses a lead out of the table and
  off the WhatsApp queue while deleting nothing and writing no CSV. Plus the
  outreach day, the fourteen-day series, and every refusal. Temp folder, no
  network.
- `test_queue.py` — the send loop's clocks and guards, every case taken from
  something that actually happened in `data/leads.db`: the day rolling over at
  05:00 so a 23:07 queue and an 01:23 send are one sitting, a stale follow-up
  getting an exit, one owner with two Google listings getting one message, the
  cap counting messages rather than queue rows, a correction not consuming a
  touch, and the ramp counting weeks you worked. Temp folder, no network.

`GEMINI_API_KEY` lives in `.env` at the repo root (loaded by `cockpit/config.py`).
`GET /api/meta` reports `gemini_key: true/false` — check there before debugging an
LLM failure.

## Guardrails (from PLAN.md §11 — these override convenience)

- **Never auto-send. Never mark sent what you didn't send.** The user presses send in
  WhatsApp; the app records it afterwards.
- **Never write to `leads`, or to any existing lead-gen table or column.** The cockpit
  gets new tables plus the two CSVs. `migrate.py` snapshots `PRAGMA table_info(leads)`
  before and after to prove it.
- **Crossing a lead out is not deleting it, and it never writes a CSV.**
  `not_interested` on a call strikes the row through and stops WhatsApp
  offering it. `donotcall.csv` outlives this database and is read back by
  every future scrape, so it stays behind the `delete` button, which asks.
- **Never modify `run.py` or `src/`.** If the CLI changes behaviour, that's a bug.
- **`config.yaml` is written by exactly one module, for exactly three blocks.**
  `places.py` splices `cities:`, `localities:` and `states:`; everything else in
  that file is hand-edited and must survive untouched. `states:` is cockpit-only
  metadata — `run.py` never reads it. See §18 and §19 of `PLAN.md`.
- **No two-way Excel sync.** SQLite is truth; Excel is generated output.
- One scrape run at a time; preflight before spawning, never after. Cities
  **queue** instead of being refused (§22 F1) — that changes who does the
  waiting, never how many browsers Google sees. Nothing auto-starts at boot.
- **One definition of "today".** `config.work_day()`, rolling over at
  `day_start_hour` (5am), not at midnight. Never `dt.date.today()` for
  anything the send loop, the cap or the dashboard reads — outreach runs past
  midnight, and a calendar day cuts one sitting in half.
- Report DONE vs PLANNED honestly. `PLAN.md` phase sections each carry a
  "Deviations from the plan above" list — add to it rather than quietly diverging.

## Architecture

### Database

`data/leads.db`. `leads` (22 cols, written only by `src/store.py`) plus the cockpit's
additive tables: `outreach`, `messages`, `runs`, `drafts`, `queue_items`, `calls`,
`call_targets`, `lead_notes`.
DDL lives in `cockpit/migrate.py` and is `CREATE TABLE IF NOT EXISTS` throughout.

Two CSVs outlive every workbook and apply across cities: `data/donotcall.csv` and
`data/clients.csv`, both appended through `src.store.GlobalList`.

`cockpit/config.py` holds a **field mapping** because the cockpit names leads in its
own words (`business_name`, `review_count`) while the DB uses the generator's
(`name`, `reviews`). A column rename in `src/store.py` should be a one-line fix there.

### Cities, states and localities

`config.yaml` is the store, because `run.py` takes a city's localities from
`localities:` and nowhere else — a locality kept anywhere else is one the
scraper never sweeps. The Generate page writes it through `cockpit/places.py`:
pick a state, type a city that isn't listed and the picker offers to add it,
and the panel under the field adds or removes localities one at a time.

Adding a city requires a state — one of India's 28 states or 8 union
territories, a fixed list in `places.INDIA_STATES`, not free text. That's what
lets a second Aurangabad or Bilaspur (both real, both under different states)
be refused with a sentence naming where the first one already is, instead of
silently merging two different cities' localities under one shared key.
`states:` is a flat `City: State` map in `config.yaml`, written and read by
`places.py` alone — `run.py` never sees it and never will, because the string
in `cities:` is what becomes the Google Maps search term and what gets matched
against every scraped address, and folding the state into that string would
break both. A city added before this field existed reports `state: null`
rather than losing anything; the Generate page offers an inline "tag it" for
those instead of hiding them.

A freshly added city gets one attempt at a starting locality list from
Gemini (`llm.suggest_localities`, called by the `POST /api/places` router
right after the write) — best-effort, silently empty if there's no key or the
call fails, and always editable afterwards the same way a manually typed
locality is. Nothing about this is required: a city with no localities is not
missing data, it means one city-wide search, which Google stops feeding at a
couple of dozen per category — which is the whole reason localities exist, so
the panel says so in words rather than showing an empty list.

The writer never reformats: it inserts or deletes single lines and leaves every
byte it didn't mean to change alone, comments included. It cannot reorder or
rename — both are a block rewrite, which is where comments get eaten, and both
are thirty seconds in a text editor.

### Backend layering

`cockpit/api/*.py` are **thin routers** — validate, call one function, shape the reply.
Anything that decides something lives in the sibling modules:

| Module | Owns |
|---|---|
| `db.py` | all lead reads, through the field map. No writes. |
| `outreach.py` | **the only writer of outreach state.** Status can change from four places (sent, skip, outcome, reply); one module owns the transition table so they cannot disagree. `record_reply` stores the reply and stops the cadence always, but applies an outcome only when handed a label — the server never fills one in from a classification. |
| `followups.py` | the policy tables only — cadence days, the six `Outcome` records saying what each does to status / next date / CSV, and which labels count as `POSITIVE` / `BAD`. |
| `places.py` | **the only writer of `config.yaml`,** and only its `cities:`, `localities:` and `states:` blocks. Splices lines instead of rewriting, then re-parses and refuses the write unless every other top-level key is unchanged. Backs the file up to `backups/config/` first. Owns `INDIA_STATES`, the fixed list a city's state is validated against. `import_places` loads a whole researched state as **one** splice; `plan_import` previews it and writes nothing. |
| `calls.py` | **the only writer of `calls` and `call_targets`,** the cold-call ledger. The four dispositions, `log`/`undo`, the newest-call joins the other modules read, and the counting. One press is an INSERT, never an edit — so a mis-click is undone, and a day's dials is a `COUNT(*)`. Touches no outreach state. |
| `notes.py` | **the only writer of `lead_notes`,** the pinned note. One row per lead, upserted, deleted when you empty it. Owns the length limit and the join every lead read carries. Writes nothing else — no status, no queue, no ledger, no CSV. |
| `queue.py` | today's queue: eligibility, cap, weekly ramp, health hold, cold sweep. |
| `runner.py` | supervises `run.py` as a subprocess; preflight, log capture, SSE. Both a scrape and a `--rebuild-only` go through `_launch`, so there is one registry and one one-at-a-time gate. |
| `stats.py` | the dashboard's arithmetic. Reads only, and **restates nothing** — cap, ramp and health come from `queue.cap_for`, "prospect"/"contactable" from `db.py`'s SQL fragments, every call figure from `calls.tally`/`calls.daily`. |
| `llm.py` | Gemini generation (touch-aware), reply classification, and a starting locality list for a city just added (`suggest_localities` — best-effort, never a reason the add itself fails). |

Adding a router is one import in `cockpit/api/__init__.py::ROUTERS`.

### The phone

The cold-calling half, added in §27 of `PLAN.md`. Four dispositions —
`callback` (needs a date), `permission` (said yes to WhatsApp: the
*interested* column), `not_picked`, `not_interested` — and one row in `calls`
per dial.

- **A dial is a dial.** Every disposition counts, `not_picked` included, and
  most calls are not picked up. `dials` is the one figure on the dashboard
  that counts an event rather than a person: ringing one owner three times is
  three dials. Everything reported as *businesses* still isn't.
- **The newest row is the lead's call state.** Never an update — a press is
  an INSERT and `undo` deletes exactly one row. Ties on the clock break by
  `MAX(id)`, because two calls logged in the same second is real.
- **`not_interested` crosses out, never deletes.** The lead stays, drawn
  struck through, and drops off the WhatsApp queue in two places:
  `queue._ELIGIBLE` and, by name, `queue._why_not`, so a hand-pick is refused
  with a sentence rather than quietly bypassing it. No CSV, no status change.
- **One definition of the day, here too.** `calls.day` is `work_day()`, and
  the `call=due` filter compares against it rather than `date('now')` — a
  filter that rolled over at midnight would drop a callback four hours before
  the dashboard did.
- **A target is not a cap.** `daily_cap` is computed by `queue.cap_for`,
  enforced by the send loop, and cannot be typed. `dial_target` is typed,
  enforced by nothing, and beating it is a good afternoon. The header counts
  dials against the target; the cap stays on the Send page and under
  `whatsapp` on the dashboard. One row per day in `call_targets`; a day with
  no row falls back to the `dial_target` knob, which is why "use the default"
  deletes the row instead of writing the number into it.
- A callback deliberately does **not** touch `next_followup_at`. The WhatsApp
  cadence and the callback list are separate promises; keeping them apart is
  what stops one corrupting the other.
- **Two kinds of note, and they are not the same thing.** `calls.note` is
  stuck to the dial it was typed on — "rang 3x, shutter down" is true of that
  Tuesday and no other day, and the drawer's call thread reads like a log
  because it is one. `lead_notes` is the standing fact about the business:
  who the owner is, that the listed number reaches the chemist next door,
  that they only pick up after four. It survives every call, is edited rather
  than appended, and is what the four dispositions deliberately do not grow
  to cover — a picker with eleven options is one you stop reading, and the
  outcomes people ask for are sentences, not forks in what you do next.
  It is joined onto every lead read (`db.search`, `db.detail`, `calls.due`)
  because the whole point of writing "ring after 4pm" is to read it *before*
  dialling; one that only appears behind a click is one you dial past.
- **Per-city dialling counts two different things and says which.**
  `calls.by_city` is two statements: the dial columns count calls, the pool
  columns count businesses. That is why a city can show 56 dials against 48
  businesses rung, and why the card puts a rule between the two halves. A
  city nobody has rung is listed at zero rather than omitted — missing reads
  as "no leads here", which is the opposite of "start here next".

### Dashboard invariants

- **Every number reconciles.** `tests/test_stats.py` recomputes each one with a
  second, separately written statement. Add a figure to the dashboard and you add
  its reconciliation there too, or phase F's acceptance test stops meaning anything.
- **People, not messages.** Anything reported as *businesses* is a
  `COUNT(DISTINCT place_id)` or a row of `leads`; only `sent` counts messages,
  and only `dials` counts calls.
- **One health rate.** The header dot, the dashboard tile and the ramp all read
  `queue.cap_for`. Below `HEALTH_MIN_SENDS` every one of them says "not enough
  sends to judge" rather than showing a green light that means nothing.
- Positive replies come from `messages.classified`, not `outreach.outcome` — an
  outcome is the lead's current verdict and would move a business into this week
  the moment you changed your mind about it.
- **A breakdown sums to the tile above it.** `calls.by_city` reconciles
  column by column against `calls.tally` and `stats.call_pool` in
  `tests/test_stats.py`. A per-city split that disagreed with its own total
  is two claims about one afternoon, and you find out which one you were
  quoting far too late.

### Send-loop invariants

- `record_sent` does the outreach update, the `messages` insert, the draft delete and
  the `queue_items` flip **in one transaction** — there is no window where the tables
  disagree. It refuses outright for `won` and `dnc`.
- **Every path that closes a queue row goes through `outreach._close_item`.** It
  looks under today's date and then under the newest still-open earlier day.
  Half the write paths used to scope to `day` and half to `place_id` alone,
  which stranded 23 rows from one evening that ran past midnight.
- **The cap counts messages, not queue rows.** `queue.sent_today` reads
  `messages` in the outreach day; `progress.messages_sent` is the number the
  throttle is enforced against, and it is named apart from `progress.sent`.
- A **skip** touches only `queue_items`; it is a statement about today, not about the
  lead. Skipped items do not consume the daily cap.
- `queue.build()` only ever appends and never reorders. Follow-ups due today come
  before new leads. It runs `outreach.sweep` first, so nothing that aged
  overnight is offered one more time. A day nobody worked is closed out as
  `expired` and its leads return to `new` — they come back on merit, not by
  sitting at `pending` for ever.
- **One owner, one conversation.** Google lists one business under several
  `place_id`s and 20 of the first 499 leads share a number. Eligibility is
  filtered by phone as well as by place: already-messaged numbers, numbers on
  today's list, and two listings inside one build. A hand-pick is refused *by
  name*, so you can see which row holds the number.
- **The ramp is earned.** `cap_for` counts distinct weeks containing an
  outbound message, not weeks since the first one, and resets after
  `ramp_gap_days` of silence.
- Health rate is counted **per business, not per message** — three touches to one
  annoyed owner is one strike — and reports "not enough sends to judge" below the
  minimum rather than showing a meaningless green light.
- `llm.py::_clean` rewrites typographic punctuation (em dash, curly quotes, ellipsis)
  into what a person types. Curly quotes are the loudest tell that a machine wrote a
  WhatsApp message.

### Sandbox

`COCKPIT_DB`, `COCKPIT_DONOTCALL` and `COCKPIT_CLIENTS` env vars point the cockpit at
copies. `config.is_sandbox()` drives a red **SANDBOX DB** banner in the header. This
exists so the send loop can be exercised end to end without recording a message that
was never sent — use it for any verification that would otherwise write real history.
With no env vars set, nothing differs. `run.py` knows nothing about them.

### Frontend

React 19 + Vite 6 + TypeScript + Tailwind **v4**. Tokens are CSS-first in
`ui/src/index.css` under `@theme` — **there is no `tailwind.config.ts`**. Fonts are
self-hosted (Latin + Latin-ext subsets only).

`ui/src/lib/api.ts` is the single typed API client; every page goes through it. State
lives in hooks beside it (`useQueue`, `useMeta`, `useRunStream`, `useStats`), and every mutating
action re-reads from the server afterwards so the page shows what the database says
rather than what it hoped happened.

`@/` aliases `ui/src/`. Vite builds to `../cockpit/static` with `emptyOutDir`.

Design language: cold slate ground, brass accent for *anything worth your attention*
(which is why a **weak** web presence is brass and a real website is dim — that's the
lead worth pitching), jade for confirmed. State is never colour-only; the queue rail
marks it with `✓ – ·` glyphs too. The user's global rules also apply — 44px tap
targets, WCAG 2.2 AA, no horizontal scroll at 320px.

### Phases

**All six are shipped** — A foundation, B generate, C leads, D send, E replies,
F health. `PLAN.md` §12–17 record what each one actually did and how it deviated;
there is no phase G in that plan. §18 records any city, and localities you can
edit from the Generate page; §19 adds a required state per city (so two same-name
cities in different states can't collide) and a Gemini-seeded starting locality
list for a city just added. §20 records the cleanup pass that deleted the
phase-1 `checks.html` page, `GET /api/status`, `components/Coming` and four
other unreachable symbols — nothing there is coming back, so don't reintroduce
a reference to it. §21 replaced the Send page's hand-pick panel with one button
per row in the Leads table (`POST /api/queue/items/{place_id}`); `QueuePicker`
is deleted and is not coming back either. §22 is the audit pass: 23 bugs found
in the running database and fixed, most of them clocks — the outreach day, the
stale-follow-up exit, the cap's source, the earned ramp, phone-level dedupe —
plus a run queue, state-level reads and a coverage table. Read §22 before
changing anything about when a lead is offered, because every rule there
replaced one that looked reasonable and was wrong. §23 added a third deep-link
scheme, `web` — `https://web.whatsapp.com/send`, opened in another tab of the
same browser so the account that sends is whichever one (Business included) is
linked in it — and made it the default; `whatsapp://` and `wa.me` are still
built and still offered on the card. §24 is the container: one image holding
the API and Chromium both, the checkout bind-mounted at `/app` because
`config.yaml`, `run.py` and the workbooks all have to stay real files on the
host, and `TZ=Asia/Kolkata` set twice because a container on UTC would break
`work_day()` silently. `DEPLOY.md` is the operator's copy of that, plus the
Oracle Cloud shape and the two reasons a cloud box is a worse home for the
*generator* half than for the cockpit. §25 added the bulk import: a researched
state arrives as a YAML file holding the same three blocks, is previewed
against the config, and is written in one splice — the city field is still
how you add the one city you thought of just now. `CITY_RESEARCH_PROMPT.md`
is the prompt that produces such a file, one state at a time. §27 adds the
phone: a `calls` ledger, four dispositions per dial, a dashboard that leads
with dials/interested/callbacks/not-picked/not-interested and keeps the
WhatsApp numbers in a section below, and a lead crossed out by a call that
stays in the table and off the send queue. §28 replaced the header's
`0/35 sent today` with `12/40 dials today` and a per-day dial target you
choose from the header or the dashboard tile. §26 rewrote
the message itself into the four blocks that actually get replies - "Hi", the
lead's own rating and review count in digits next to the gap, a site that is
already built and free to look at, and one line asking for a "Yes" - and made
the sign-off three lines (person, studio, bare domain). The numbers are built
in code by `llm._reputation`, not phrased by the model: "great reviews" is a
message fifty owners got this week. §29 adds the pinned note — one free-text
note per lead in `lead_notes`, shown under the business name in the Leads
table and first in the drawer, which is what the four dispositions
deliberately do not grow to cover — and "cold calls by city" on the
dashboard, one card per city splitting dials from businesses rung.

Outcome buttons shipped early, in D, because the single-writer rule put them in
`outreach.py`. The eight-week series on the dashboard is **two charts, not one**:
messages sent and businesses that replied differ by an order of magnitude, and one
frame with two y-scales would make three replies look like a good week against
thirty sends.

Two rules survive from E and are worth keeping. Classification **proposes**; the
label that gets applied is the one in the request body, so a `donotcall.csv` row is
never written on a model's guess, and the write path works with no key at all. And
a lead already `won` or `dnc` refuses a label before anything is written — the
reply is still worth storing, but it is not a reason to reopen a closed lead.
