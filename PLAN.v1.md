# Outreach Cockpit 



## Mission

Build a local **outreach cockpit** on top of this existing lead-generator repo. It lets me
send AI-personalised **WhatsApp cold messages** to the local businesses already in
`data/leads.db`, **one at a time with manual send**, and it tracks replies, follow-ups, and
outreach health. Build it as a **new `cockpit/` module**. Do **not** rewrite the existing pipeline.

---

## What this repo already is (context — don't re-derive it)

- Python cold-outreach lead generator for a one-person web-design agency in NE India.
- Pipeline: scrape Google Maps → grade each website → score the lead → store in SQLite
  `data/leads.db` (**source of truth, keyed on `place_id`**, see `src/store.py`) → write one
  Excel workbook per city via `src/excel/`.
- Rich per-lead fields already exist: business name, phone, web status
  (None / Social Only / Free Builder / Dead Site / Real Site), web issues, area/locality,
  rating, review count, owner name, a pre-filled wa.me link, plus working columns
  (STATUS, next follow-up, notes, attempts, outcome, quote).
- The `PITCH` sheet holds opener scripts matched to web status.
- Cross-city CSVs: `data/donotcall.csv` (never contact again, any city) and
  `data/clients.csv` (WON — never returns as a cold lead).

---

## Locked decisions (do not re-litigate)

1. **Base = this repo.** The cockpit is a new `cockpit/` module that reads `leads.db`
   directly. No second database, no Postgres, no migration of leads out of SQLite.
2. **Send is MANUAL.** Target: WhatsApp Desktop on the same laptop. The cockpit builds a
   deep link that opens the chat with the message pre-filled; I press enter in WhatsApp and
   click "Sent" in the cockpit. **No automated sending** — auto-sending cold WhatsApp to
   strangers gets the number permanently banned. Pressing send is not the bottleneck;
   writing the message and remembering the follow-up is.
3. **AI = Gemini free tier** via the current `google-genai` SDK (`from google import genai`,
   `genai.Client()`). **Not** the legacy `google-generativeai` package. The model string is a
   config/env knob (`GEMINI_MODEL`, default a Flash model) because model names keep changing.
4. **Messages are Hinglish** (English + Hindi mix), personalised from the lead's real fields,
   **few-shot-primed from the repo's `PITCH` openers** so they sound like the existing pitches,
   not generic bot text. Each message must open with a concrete fact from that business's data
   so it can't read as a mass blast.
5. **SQLite is the single source of truth. Excel becomes a GENERATED report only.** The cockpit
   is the **sole writer** of the working columns (status / outcome / follow-up / notes /
   attempts). I stop editing those in Excel. **Do NOT build two-way Excel sync** — if both the
   app and the sheet can edit status they will disagree and silently lose data.

---

## Reality limits to design around (these are constraints, not bugs to fix)

- The cockpit **cannot read my WhatsApp.** Cold outbound has no inbox API. Replies are handled
  by me **pasting the reply text** (AI classifies it) or **tapping an outcome button**.
- The cockpit **cannot detect blocks.** WhatsApp gives no signal. "Blocked me" is a manual
  outcome I log — but surface the **block/negative rate** as a health signal so I can slow down
  before I lose the number.
- Therefore: **no background worker, no mailbox polling, no OAuth.** Keep it a single local
  FastAPI app + one page.

---

## New tables — create exactly these, additively

Create in `leads.db`. Key on `place_id`. **Never** alter or drop existing lead-gen tables/columns.

```sql
CREATE TABLE IF NOT EXISTS outreach (
    place_id         TEXT PRIMARY KEY,   -- FK -> existing leads table's place_id
    status           TEXT DEFAULT 'new', -- new | queued | sent | replied | cold | won | dnc
    outcome          TEXT,               -- positive | not_now | negative | wrong_number | no_reply
    attempt_count    INTEGER DEFAULT 0,
    last_touch_at    TEXT,               -- ISO8601
    next_followup_at TEXT,               -- ISO8601 date; NULL = nothing scheduled
    block_flag       INTEGER DEFAULT 0,  -- 1 = I reported this number blocked me
    updated_at       TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id    TEXT NOT NULL,
    direction   TEXT NOT NULL,           -- 'out' (I sent) | 'in' (their reply)
    body        TEXT NOT NULL,
    classified  TEXT,                    -- for 'in' rows: the AI label, if any
    created_at  TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_place    ON messages(place_id);
CREATE INDEX IF NOT EXISTS idx_outreach_followup ON outreach(next_followup_at);
```

---

## First actions — do these BEFORE writing any feature code

1. **Discover the schema.** Read `data/leads.db`, list the leads table name and its real column
   names. Map these logical fields to actual columns: `place_id`, `phone`, `business_name`,
   `web_status`, `web_issues`, `area`, `rating`, `review_count`, `owner_name`. Put the mapping
   in one config dict. **If any mapping is ambiguous, ASK me — do not guess.**
2. **Deep-link scheme.** Support **both** `whatsapp://send?phone=&text=` and
   `https://wa.me/<phone>?text=` behind a config flag (default `whatsapp://`). I'll tell you
   which one pre-fills reliably on my machine after I test.
3. **Print the plan + the field mapping and wait for my OK** before starting Phase 2 code.

---

## Architecture

- `cockpit/` — FastAPI backend + one HTML/JS page, run locally
  (`uvicorn cockpit.app:app --reload`).
- Reads leads from `leads.db`; writes outreach state only to the new `outreach` / `messages`
  tables (+ the existing CSVs).
- A generate step (re)writes the Excel report from the DB using the existing `src/excel/`
  writer; the working columns are now read-only/generated.
- All LLM calls isolated in `cockpit/llm.py` (`generate_message`, `classify_reply`). Gemini
  key from env, never in code.

---

## Phased plan

Build in order. Mark a phase **DONE only when its acceptance test passes.** Keep a real
DONE-vs-PLANNED checklist; **never report planned work as done.**

### Phase 1 — Setup & de-risk
- `cockpit/` module with: `migrate.py` (creates the two tables above, idempotent),
  `inspect_db.py` (prints schema), `llm.py` (Gemini callable), minimal `app.py` serving a
  deep-link test page with both link schemes.
- **Acceptance:** tables exist; Gemini returns a sample Hinglish message + classifications;
  the deep link opens WhatsApp Desktop pre-filled.

### Phase 2 — Send loop (MVP; after this I can message today)
- **Queue builder:** today's queue = new leads (capped at the daily limit) + follow-ups due
  today; filter out anyone in `donotcall.csv` / `clients.csv`; order by priority score;
  prospects (no/weak website) first.
- **Morning batch:** generate one personalised Hinglish message per queued lead in a single
  batch, few-shot-primed from `PITCH`, with retry/backoff for Gemini rate limits. Store drafts.
- **UI:** one lead at a time — show the personalising facts, an **editable** message box, an
  "Open in WhatsApp" button (deep link), and outcome buttons. On "Sent": log the message to
  `messages` (direction='out'), bump `attempt_count`, set `last_touch_at`, schedule the next
  follow-up.
- **Pacing / ramp:** enforce a configurable daily cap that ramps up (start ~20–30/day, climb
  as block rate stays low). Show progress (e.g. "24 / 30 today").
- **Acceptance:** I can process a real day's queue end to end and it writes back correctly.

### Phase 3 — Replies & follow-ups
- Paste-a-reply box → `classify_reply` → `positive | not_now | negative | wrong_number` →
  store as `messages` (direction='in', classified) and update `outcome`.
- **A real reply STOPS the follow-up sequence for that lead.**
- **No-reply cadence:** touch 2 at **+3 days** (different angle — lead with a specific web
  issue instead of the opener), touch 3 at **+5 days**, then mark **cold** and stop.
- **Post-reply rules reuse the existing lead-gen logic** (Quote Sent → +4 days, Later → +90,
  No Answer → tomorrow, etc.).
- positive / WON → append to `data/clients.csv`; negative / "stop" / wrong-number → append to
  `data/donotcall.csv`. Reuse the existing CSV handling.
- **Acceptance:** a pasted reply reschedules or stops correctly and updates the CSVs.

### Phase 4 — Health & reporting
- Dashboard: block rate, negative rate, **positive replies per week (counted per business,
  not per message)**, pipeline by status.
- Early-warning: if block+negative rate over the last N sends crosses a threshold, warn me and
  suggest lowering the daily cap.
- "Regenerate Excel" action that rewrites the report from the DB via `src/excel/`.
- **Acceptance:** dashboard numbers reconcile with the `messages` / `outreach` tables.

---

## Guardrails (repeat — these override convenience)

- Never auto-send. Never mark a message "sent" that I didn't actually send.
- Never write to existing lead-gen tables/columns; only the new tables + the existing CSVs.
- No two-way Excel sync; Excel is generated output.
- Ask before assuming schema. Distinguish DONE from PLANNED in every status you report.
- Keep the Gemini key in env, never in code.

---

## Confirm with me before you code Phase 2

1. The leads table name + the field→column mapping you inferred.
2. Which deep-link scheme pre-filled on my machine.
3. My starting daily cap and ramp step.