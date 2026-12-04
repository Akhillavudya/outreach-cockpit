/**
 * The one place that knows the backend exists.
 *
 * Same-origin in production (FastAPI serves this bundle); proxied by Vite in
 * dev. Either way the paths here are the paths in cockpit/api/, so a rename
 * on one side is a type error on the other.
 */

/** Which language a draft is written in. The three the prompt actually
 * enforces — `llm.py` owns the list and the API hands it over. */
export type LanguageKey = "english" | "hinglish" | "hindi";

export type LanguageOption = { key: LanguageKey; label: string };

/** Who the messages say they are from, and what they sign off with. From
 * config.yaml, shown on the Send page so a wrong name is caught before it
 * goes out rather than after.
 *
 * `signoff` is the three lines every message actually ends with — person,
 * studio, domain — newline-separated, so render it as lines or joined, never
 * as a single word. */
export type Sender = {
  name: string;
  brand: string;
  site: string;
  url: string;
  signoff: string;
};

/**
 * A city as config.yaml holds it: the name `run.py --city` takes, the
 * localities it sweeps one search at a time, and how many leads it has
 * already produced.
 *
 * An empty `localities` is not missing data — it means one city-wide search,
 * which Google throttles at a couple of dozen results per category.
 *
 * `state` groups the picker and is what lets a second Aurangabad or Bilaspur
 * be refused with a sentence saying where the first one already is — `run.py`
 * never sees it. Null on a city added before this field existed.
 */
export type Place = {
  city: string;
  state: string | null;
  localities: string[];
  leads: number;
};

export type PlaceList = {
  cities: Place[];
  /** India's states and union territories, fixed — the picker's options,
   * not just what's currently in use. */
  states: string[];
};

/** One city in an import file, and what loading it would do.
 *
 * `add` is a new city, `extend` is one already on the list picking up
 * localities it hasn't got, `skip` is one the file has nothing new to say
 * about. A city already listed is never re-stated: the config is what you
 * have edited since, the file is only a proposal.
 */
export type ImportRow = {
  city: string;
  state: string;
  action: "add" | "extend" | "skip";
  /** The localities that would be written — already minus the ones there. */
  add: string[];
  /** How many it has now. */
  have: number;
  note: string | null;
};

export type ImportPlan = {
  cities: ImportRow[];
  totals: {
    add: number;
    extend: number;
    skip: number;
    localities: number;
    rejected: number;
  };
  /** Names the file couldn't offer, each with the sentence saying why —
   * a character `run.py` can't put in a search, a city listed twice, a
   * city with no state. The rest of the file still imports. */
  rejected: { name: string; reason: string }[];
};

export type Meta = {
  cities: string[];
  categories: string[];
  messageable: number;
  leads_total: number;
  scraped: { city: string; n: number }[];
  migrated: boolean;
  gemini_key: boolean;
  model: string;
  languages: LanguageOption[];
  default_language: LanguageKey;
  sender: Sender;
  /** Which database this process is writing to. */
  db: string;
  /** True when that isn't data/leads.db — a copy, for trying the send loop
   * without recording a message that was never sent. */
  sandbox: boolean;
  link_scheme: string;
  /** The cap after the ramp and any health hold — not the raw config number. */
  daily_cap: number;
  cap_detail: Cap;
  today: { date: string; planned: number; sent: number; skipped: number };
  /** The header's headline: dials today against the day's target. Null until
   * the migration has run, so the strip shows nothing rather than 0/0. */
  dials_today: DialTarget | null;
};

/** Where a lead stands. `new` is synthesised for leads with no outreach row,
 * which is every one of them until phase D writes the first. */
export type OutreachStatus =
  | "new" | "queued" | "sent" | "replied" | "cold" | "won" | "dnc";

export type Outreach = {
  status: OutreachStatus;
  outcome: string | null;
  attempts: number;
  last_touch_at: string | null;
  next_followup_at: string | null;
  blocked: boolean;
  /** Set aside for later — hidden from the default Leads view. Cockpit-only,
   * reversible, and unrelated to outreach status. */
  archived: boolean;
};

/** What came of a phone call. The cold-calling half of the tool: the four
 * things that actually happen when you ring a local business.
 *
 * `not_interested` is the one with a consequence — the lead is struck through
 * wherever it appears and stops being offered for WhatsApp. It deletes
 * nothing and writes no CSV; that is still the `delete` button, which asks. */
export type CallOutcome =
  | "callback" | "permission" | "not_picked" | "not_interested";

/** One button in the call bar, straight off the server so a label here can't
 * drift from the row it writes. */
export type Disposition = {
  key: CallOutcome;
  label: string;
  /** What the dashboard calls this column. */
  tally: string;
  interested: boolean;
  /** True when logging it strikes the lead out. */
  crosses: boolean;
  /** True when it is meaningless without a date — only `callback` is. */
  needs_date: boolean;
  hint: string;
};

/** Where a lead stands on the phone. Always this shape, even for a business
 * nobody has rung: zero dials, not null.
 *
 * `last` is the newest call logged, and it is the whole state — ring a lead
 * again after booking a callback and the callback is superseded, which is why
 * `callback_at` goes null the moment `last` stops being `callback`. */
export type CallState = {
  /** Calls placed, not businesses. Ringing one owner three times is three. */
  dials: number;
  last: CallOutcome | null;
  last_at: string | null;
  /** Set only while `last` is `callback`. */
  callback_at: string | null;
  note: string | null;
  /** `last` is `not_interested` — strike the row through. */
  crossed: boolean;
  /** `last` is `permission` — they said yes to WhatsApp. */
  interested: boolean;
};

/** One dial, as the drawer's history lists it. */
export type CallLog = {
  id: number;
  /** The outreach day it counted against — rolls over at 5am, not midnight. */
  day: string;
  outcome: CallOutcome;
  callback_at: string | null;
  note: string | null;
  created_at: string;
};

/**
 * The pinned note: one standing fact about the business, in your own words.
 *
 * Not the same thing as `CallState.note`, and the difference is worth
 * holding on to. A call note is stuck to the dial it was typed on — "rang
 * 3x, shutter down" is true of that Tuesday and no other day. This one is
 * what you want in front of you *before* you dial: who the owner is, that
 * the listed number reaches the chemist next door, that they only pick up
 * after four. It survives every call and is edited rather than appended.
 *
 * Null, never `""` — a lead with no note has no note, and the table's
 * question is whether there is anything to read.
 */
export type LeadNote = {
  body: string;
  updated_at: string;
};

export type Lead = {
  place_id: string;
  name: string;
  phone: string | null;
  /** Bare digits. Empty for the 60 leads the scrape found no number for. */
  phone_digits: string | null;
  area: string | null;
  city: string;
  category: string;
  web_status: string | null;
  issues: string[];
  rating: number | null;
  reviews: number | null;
  website: string | null;
  chain: string | null;
  closed: boolean;
  maps_link: string | null;
  is_prospect: boolean;
  last_updated: string | null;
  outreach: Outreach | null;
  /** What the phone last said. Null only on the two endpoints that hand back
   * a lead without joining the ledger. */
  calls: CallState | null;
  /** The pinned note, or null when nobody has written one. */
  note: LeadNote | null;
};

export type Message = {
  id: number;
  direction: "out" | "in";
  body: string;
  classified: string | null;
  created_at: string;
};

/** A lead plus the fields only worth reading once you've opened one. */
export type LeadDetail = Lead & {
  lead_id: string;
  address: string | null;
  hours: string | null;
  call_window: string | null;
  first_seen: string | null;
  web_issues_raw: string | null;
  messages: Message[];
  /** Every dial against this lead, newest first. */
  call_log: CallLog[];
};

export type CategoryNode = {
  name: string;
  total: number;
  prospects: number;
  contactable: number;
  touched: number;
};

export type CityNode = Omit<CategoryNode, "name"> & {
  city: string;
  /** From config.yaml's `states:`, applied at read time — there is no state
   * column in `leads` and there never will be. Null for a city added before
   * that block existed. */
  state: string | null;
  categories: CategoryNode[];
};

export type LeadTree = {
  cities: CityNode[];
  total: number;
  /** Only the states that actually have leads, biggest first. A picker
   * offering all 36 would be mostly dead ends. */
  states: { state: string; total: number }[];
  /** The web_status values that count as a prospect, straight from the SQL. */
  weak_web: string[];
};

export type LeadQuery = {
  city?: string;
  /** Every configured city under it. Ignored when `city` is set, because a
   * city already names exactly one state. */
  state?: string;
  category?: string;
  /** `prospect` · `has_site` · an exact web_status. */
  web?: string;
  status?: string;
  q?: string;
  contactable?: boolean;
  /** Show only archived leads. Leaving it off is what hides them. */
  archived?: boolean;
  /** `uncalled` · `called` · `due` (a callback that has come due) · one of
   * the four dispositions. `uncalled` is the list you work down. */
  call?: string;
  sort?: string;
  page?: number;
  per_page?: number;
};

export type LeadPage = {
  total: number;
  page: number;
  per_page: number;
  leads: Lead[];
};

export const SORTS = [
  { value: "priority", label: "priority" },
  { value: "name", label: "name" },
  { value: "reviews", label: "reviews" },
  { value: "rating", label: "rating" },
  { value: "area", label: "area" },
  { value: "recent", label: "last updated" },
] as const;

/** One `python run.py ...`, as the runs table records it. */
export type Run = {
  id: number;
  city: string;
  /** `["*"]` means --all-categories. */
  categories: string[];
  argv: string[];
  /** `--rebuild-only`: the workbook written again from the database, no
   * scrape. Derived from `argv` on the server, so it can't disagree with it. */
  rebuild: boolean;
  /** `queued` = accepted, waiting its turn. One scrape at a time is a hard
   * rule; being the scheduler for it is not. */
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  started_at: string;
  finished_at: string | null;
  exit_code: number | null;
  leads_new: number | null;
  leads_updated: number | null;
  on_list: number | null;
  /** Which localities this run actually searched, read off the same stdout
   * the totals come from. Empty for a city-wide run and for one served
   * entirely from cache — neither prints a per-locality line. */
  localities_done: string[];
  /** Coarse phase, live runs only. */
  step: string | null;
  live: boolean;
  queued: boolean;
};

export type RunRequest = {
  city: string;
  categories: string[];
  all_categories: boolean;
  refresh: boolean;
  limit: number | null;
  no_website_check: boolean;
};

/** A sweep of several cities, worked one after another. Pass `cities`, or
 * pass `state` and let the server expand it to every city under it. */
export type QueueRunRequest = Omit<RunRequest, "city"> & {
  city?: string;
  cities: string[];
  state?: string;
};

/** Per city: what is configured, what has been swept, what came back. The
 * table that says where the next few hundred leads actually are — a lead
 * count alone can't tell a finished city from one with a single locality. */
export type Coverage = {
  city: string;
  state: string | null;
  /** Localities in config.yaml. Zero means one city-wide search. */
  localities: number;
  leads: number;
  prospects: number;
  /** Localities that produced at least one lead — the only evidence one was
   * ever actually reached. */
  areas_seen: number;
  categories_seen: number;
  /** Leads per configured locality, or null when there are none. The number
   * that ranks the work: thin here means barely swept, not empty. */
  per_locality: number | null;
  /** The last run that actually finished. A cancelled or failed sweep is not
   * a sweep. */
  last_swept_at: string | null;
  sweeps: number;
  last_lead_at: string | null;
  /** Leads in the database for a city no longer in config.yaml. */
  unconfigured?: boolean;
};

export type CoverageReport = {
  cities: Coverage[];
  states: {
    state: string;
    cities: number;
    leads: number;
    localities: number;
    prospects: number;
  }[];
  /** Cities with no state tagged — the Generate page offers to fix these. */
  untagged: string[];
};

// --- the day's queue -----------------------------------------------------

/** Why this lead is on today's list. A follow-up is a commitment; a new lead
 * is an option, which is why follow-ups are placed first. `manual` is neither
 * — it's a lead you went and picked yourself. */
export type QueueReason = "new" | "followup" | "manual";

/** `skipped` says something about your afternoon, not about the lead — it is
 * offered again tomorrow. `expired` is a day you planned and never worked,
 * closed out by the next build; its leads come back on merit. */
export type QueueState = "pending" | "sent" | "skipped" | "expired";

export type Draft = {
  body: string;
  touch: number;
  model: string | null;
  /** Which language it came out in. Null on drafts written before the
   * language option existed. */
  lang: LanguageKey | null;
  created_at: string;
};

export type QueueItem = {
  position: number;
  reason: QueueReason;
  state: QueueState;
  /** Which message this would be: 1 opener, 2 issue angle, 3 last. */
  touch: number;
  /** How many days past due this follow-up is, or null if it isn't. One
   * definition, computed server-side, so the card and the rail can't come to
   * different answers — a date rendered identically whether it was due
   * tomorrow or three days ago is what made a wedged follow-up look like a
   * display that had stopped updating. */
  overdue_days: number | null;
  /** How many times this business has been skipped, ever. A skip is about
   * your afternoon — nine in a row has stopped being. */
  skips: number;
  lead: Lead;
  draft: Draft | null;
};

/** Block + negative as a share of the last N worked businesses. Counted per
 * business, so three touches to one annoyed owner is one strike, not three. */
export type Health = {
  window: number;
  /** How far back the window is allowed to reach. Without it, two bad
   * outcomes from March kept dragging on a rate meant to describe this week. */
  days: number;
  sends: number;
  bad: number;
  rate: number;
  threshold: number;
  /** True when the ramp is frozen because the rate went over. */
  held: boolean;
  min_sends: number;
};

/** The cap and the arithmetic that produced it — returned in full because a
 * number that silently changed from 30 to 25 costs an evening. */
export type Cap = {
  cap: number;
  base: number;
  step: number;
  ceiling: number;
  /** Steps earned. Weeks you actually sent in, minus the first — not weeks
   * elapsed, which would hand you the ceiling after a month of doing nothing. */
  weeks: number;
  /** Distinct weeks containing an outbound message. */
  weeks_worked: number;
  /** Days since the last message left, or null if none ever has. */
  idle_days: number | null;
  /** True when that gap passed `gap_days` and the ramp started over. */
  rested: boolean;
  gap_days: number;
  health: Health;
};

export type OutcomeOption = {
  key: string;
  label: string;
  status: OutreachStatus;
  /** Days until the next contact, or null when this ends the sequence. */
  days: number | null;
  csv: "donotcall" | "clients" | null;
  final: boolean;
};

/** What queueing one lead from the Leads table left it as. `on_list` is
 * always true — a refusal is a 409 with the reason in a sentence, and a lead
 * already on today's list is the state you asked for, not an error. */
export type Queued = Outreach & { on_list: boolean };

/** What today's list has come to. `sent` counts queue rows flipped; and
 * `messages_sent` counts what actually left — the number the cap is judged
 * on. Named apart on purpose: conflating them is what let a night session
 * send twice its cap. */
export type QueueProgress = {
  planned: number;
  sent: number;
  skipped: number;
  pending: number;
  expired: number;
  messages_sent: number;
};

export type Queue = Cap & {
  day: string;
  items: QueueItem[];
  progress: QueueProgress;
  outcomes: OutcomeOption[];
  languages: LanguageOption[];
  default_language: LanguageKey;
  link_scheme: string;
  max_touches: number;
  /** Only on a build response. */
  added?: number;
  /** True when the pool ran dry before the cap was reached. */
  exhausted?: boolean;
  removed?: number;
};

/** The three ways to hand a pre-typed message to WhatsApp. `web` opens
 * web.whatsapp.com in another tab of this browser, so the account that
 * answers is whichever one is linked there — WhatsApp Business included;
 * `whatsapp` hands off to WhatsApp Desktop; `wa.me` redirects to one of the
 * two. `link_scheme` says which the machine is set to open first. */
export type LinkScheme = "web" | "whatsapp" | "wa.me";

export type WhatsAppLinks = Record<LinkScheme, string>;

// --- the dashboard -------------------------------------------------------

/** The pool, before anyone worked any of it. `archived` is reported beside
 * the rest rather than subtracted from it — archiving is a visibility switch
 * in the Leads table, not a state a lead is in. */
export type StatTotals = {
  leads: number;
  contactable: number;
  prospects: number;
  archived: number;
  /** Businesses messaged at least once. */
  messaged: number;
  /** Businesses that have written back at least once. */
  replied: number;
};

export type PipelineRow = { status: OutreachStatus; leads: number };

export type CityStats = {
  city: string;
  state?: string | null;
  leads: number;
  prospects: number;
  contactable: number;
  messaged: number;
  replied: number;
  won: number;
};

/** One week. `sent` counts messages; everything else counts businesses. */
export type WeekStats = {
  sent: number;
  businesses: number;
  replied: number;
  positive: number;
};

/** Dials and how they broke down, over one range of outreach days.
 *
 * `dials` is the only figure in the whole dashboard that counts an event
 * rather than a person — the thing being measured is the afternoon, not the
 * pipeline. Everything under `CallPool` counts businesses. */
export type CallTally = {
  dials: number;
  callback: number;
  permission: number;
  not_picked: number;
  not_interested: number;
};

/** How far down the callable list you are. Businesses, not dials. */
export type CallPool = {
  /** Have a number and are open for business. */
  callable: number;
  /** Of those, rung at least once. */
  called: number;
  left: number;
  /** Struck out: the last call said not interested. */
  crossed: number;
};

/** What today is aiming at, and how far through it you are.
 *
 * A target, not a cap. `daily_cap` is a ceiling the send loop enforces and
 * refuses to cross; this is a number you typed, nothing checks it, and going
 * over is a good afternoon. `source` says whether you chose it or it came
 * from the `dial_target` knob, which is what lets the header show the two
 * differently.
 */
export type DialTarget = {
  day: string;
  target: number;
  dials: number;
  /** Floors at zero — two over the target is not minus two to go. */
  left: number;
  hit: boolean;
  source: "set" | "default";
  /** What the knob says, for the "back to the default" button. */
  default: number;
  set_at: string | null;
};

/**
 * One city's dialling, and how much of it is left.
 *
 * Two kinds of number in one row, so it is worth being explicit about which
 * is which. `dials` and the four dispositions count **calls** — ringing one
 * owner three times is three. `callable`, `called`, `left` and `crossed`
 * count **businesses**. That is why a city can show 56 dials against 48
 * businesses rung: the difference is the ones you tried twice.
 *
 * These rows sum to the totals above them — `CallPool` is this list added
 * up, and `tests/test_stats.py` checks that it is.
 */
export type CityCalls = CallTally & {
  city: string;
  /** Dials in this city today. The afternoon, per place. */
  today: number;
  leads: number;
  /** Have a number and are open for business. */
  callable: number;
  /** Of those, rung at least once. */
  called: number;
  /** Numbers you have not tried yet. */
  left: number;
  /** Struck out: the last call said not interested. */
  crossed: number;
};

export type CallStats = {
  day: string;
  today: CallTally;
  week: CallTally & { start: string; end: string };
  /** Every dial ever logged. */
  total: CallTally;
  /** Fourteen days, oldest first, quiet days at zero rather than missing. */
  daily: (CallTally & { day: string })[];
  /** Outstanding callbacks, and how many of those are already due. */
  callbacks: { booked: number; due: number };
  /** Today's dial target and progress towards it. */
  target: DialTarget;
  pool: CallPool;
  /** Where the dialling happened. Sums to `pool` and to `total`. */
  cities: CityCalls[];
  /** The same four buttons the Leads table offers. */
  dispositions: Disposition[];
};

export type Stats = {
  day: string;
  totals: StatTotals;
  pipeline: PipelineRow[];
  cities: CityStats[];
  /** This week, from Monday. Bounded at both ends, so a row dated into the
   * future can't count as this week forever. */
  week: WeekStats & { start: string; end: string };
  /** Eight weeks, oldest first, zeros included. */
  weekly: (WeekStats & { week: string })[];
  /** The phone. First on the page, because it is the channel worked first. */
  calls: CallStats;
  today: { planned: number; sent: number; skipped: number; pending: number };
  /** The same cap and health the Send page enforces, not a second opinion. */
  cap: Cap;
  runs: Run[];
};

// --- replies -------------------------------------------------------------

/** An outcome as the Replies page offers it. `classifier` marks the four the
 * model is allowed to propose; `won` and `blocked` are only ever your call. */
export type ReplyLabel = OutcomeOption & { classifier: boolean };

/** A lead in one of the inbox lists. `last_out` is the last thing you said to
 * them — enough to recognise the conversation without opening it.
 *
 * On the `due` list only, three more: whether this follow-up is already on
 * today's Send list, whether it has gone out today, and how late it is. The
 * two lists are separate queries over the same rows and used to say nothing
 * about each other, which is what made one queue feel like two. */
export type InboxLead = Lead & {
  last_out?: string | null;
  replies?: number;
  on_queue?: boolean;
  sent_today?: boolean;
  overdue_days?: number | null;
};

export type LoggedReply = {
  id: number;
  place_id: string;
  body: string;
  classified: string | null;
  created_at: string;
  name: string | null;
  area: string | null;
  city: string | null;
  status: OutreachStatus;
  outcome: string | null;
};

export type Inbox = {
  day: string;
  /** Messaged, not closed out — the leads a reply could belong to. */
  awaiting: InboxLead[];
  /** Follow-ups due on or before today. A list to look at, not to work. */
  due: InboxLead[];
  recent: LoggedReply[];
  labels: ReplyLabel[];
};

/** What the model made of a pasted reply. `label` is null when it won't
 * commit, which is a real answer and not a failure. */
export type Classification = { label: string | null; reason: string };

export type ReplyResult = Outreach & {
  label: string | null;
  /** The status it had before — so the page can say what changed. */
  was: OutreachStatus;
  outcome_applied: string | null;
  csv: { file: string; path: string; added: boolean } | null;
};

export type SentState = Outreach & { touch: number };

export type OutcomeResult = Outreach & {
  csv: { file: string; path: string; added: boolean } | null;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...init,
    });
  } catch {
    // The server being down is the common case in dev, and "Failed to fetch"
    // does not tell you that.
    throw new ApiError(0, "Can't reach the cockpit API. Is uvicorn running?");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(
      res.status,
      body?.error ?? body?.detail ?? `${res.status} ${res.statusText}`,
    );
  }
  return res.json() as Promise<T>;
}

/** Only the keys that carry a value, so the URL says what was actually asked. */
function query(params: Record<string, unknown>): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false)
      continue;
    q.set(key, String(value));
  }
  const qs = q.toString();
  return qs ? `?${qs}` : "";
}

export const api = {
  meta: () => request<Meta>("/api/meta"),
  /** Every number on the dashboard, in one read — they are all facts about
   * the same moment, and four requests would let them disagree. */
  stats: (weeks = 8) => request<Stats>(`/api/stats?weeks=${weeks}`),
  excel: {
    /** `python run.py --city X --rebuild-only`. Scrapes nothing: it writes
     * the call sheet again from the database, merging back the columns you
     * own in the workbook. A 409 is a preflight refusal in a sentence. */
    rebuild: (city: string) =>
      request<Run>("/api/excel/rebuild", {
        method: "POST",
        body: JSON.stringify({ city }),
      }),
  },
  leads: {
    /** Cities → categories → counts. The tabs and section headers. */
    tree: () => request<LeadTree>("/api/leads/tree"),
    list: (params: LeadQuery = {}) =>
      request<LeadPage>(`/api/leads${query(params)}`),
    detail: (placeId: string) =>
      request<LeadDetail>(`/api/leads/${encodeURIComponent(placeId)}`),

    /** Write this lead's next message and keep it. Slow — it's a Gemini call,
     * which is why nothing calls it on its own: it runs when you press the
     * button, never because you looked at a lead. */
    draft: (placeId: string, language?: LanguageKey) =>
      request<{
        message: string;
        touch: number;
        model: string | null;
        lang: LanguageKey | null;
        state: Outreach;
      }>(`/api/leads/${encodeURIComponent(placeId)}/draft`, {
        method: "POST",
        body: JSON.stringify({ language: language ?? null }),
      }),

    /** Every deep-link scheme for a body, because which one pre-fills the
     * WhatsApp box is a property of the machine, not of the code. `web` is
     * web.whatsapp.com — another tab of this browser, and so whichever
     * account (Business included) is linked in it. */
    links: (placeId: string, message: string) =>
      request<WhatsAppLinks>(
        `/api/leads/${encodeURIComponent(placeId)}/links`,
        { method: "POST", body: JSON.stringify({ message }) },
      ),

    /** Record that YOU sent it. Nothing in this app sends anything. The body
     * posted is what was in the box, not what the draft said.
     *
     * `correction` is a second message to a business already messaged today.
     * It lands in the history and counts against the cap, but it does not
     * consume a touch or push the follow-up date out — a correction is not
     * message 2 of 3. */
    sent: (placeId: string, message: string, correction = false) =>
      request<SentState>(`/api/leads/${encodeURIComponent(placeId)}/sent`, {
        method: "POST",
        body: JSON.stringify({ message, correction }),
      }),

    skip: (placeId: string) =>
      request<Outreach>(`/api/leads/${encodeURIComponent(placeId)}/skip`, {
        method: "POST",
      }),

    outcome: (placeId: string, outcome: string, note = "") =>
      request<OutcomeResult>(
        `/api/leads/${encodeURIComponent(placeId)}/outcome`,
        { method: "POST", body: JSON.stringify({ outcome, note }) },
      ),

    /** Log what came back. The reply is always stored and the cadence always
     * stops; the outcome is applied only if you pass a label you confirmed —
     * the server never fills one in from a classification. */
    reply: (placeId: string, text: string, label: string | null, note = "") =>
      request<ReplyResult>(`/api/leads/${encodeURIComponent(placeId)}/reply`, {
        method: "POST",
        body: JSON.stringify({ text, label, note }),
      }),

    /** Set aside for later, or bring back. Reversible — nothing about the
     * lead's outreach status or the CSVs changes either way. */
    archive: (placeId: string, archived = true) =>
      request<Outreach>(`/api/leads/${encodeURIComponent(placeId)}/archive`, {
        method: "POST",
        body: JSON.stringify({ archived }),
      }),

    /** Not worth pursuing, period. Marks it do-not-call, writes
     * donotcall.csv, and archives it — the permanent version of `archive`. */
    remove: (placeId: string, note = "") =>
      request<OutcomeResult>(`/api/leads/${encodeURIComponent(placeId)}/delete`, {
        method: "POST",
        body: JSON.stringify({ note }),
      }),
  },
  /**
   * The cold-calling ledger. Every press is one row in `calls`, never an
   * update — which is why the mis-click fix is `undo` rather than pressing a
   * different button, and why "how many dials today" is a COUNT you could
   * check by hand.
   */
  calls: {
    /** The four buttons and what each one does. */
    catalogue: () =>
      request<{ dispositions: Disposition[] }>("/api/calls/catalogue"),
    /** The day's tally. The outreach day, so an evening past midnight is
     * still one afternoon's work. */
    today: (day?: string) =>
      request<
        CallTally & {
          day: string;
          callbacks: { booked: number; due: number };
          target: DialTarget;
        }
      >(`/api/calls/today${query({ day })}`),
    /** What the day is aiming at, and how far through it you are. */
    target: (day?: string) =>
      request<DialTarget>(`/api/calls/target${query({ day })}`),
    /** Choose it. One row per day, overwritten in place — a target is a
     * decision about this afternoon, not a history worth keeping. */
    setTarget: (target: number, day?: string) =>
      request<DialTarget>("/api/calls/target", {
        method: "PUT",
        body: JSON.stringify({ target, day: day ?? null }),
      }),
    /** Back to the `dial_target` knob for this day. */
    clearTarget: (day?: string) =>
      request<DialTarget>(`/api/calls/target${query({ day })}`, {
        method: "DELETE",
      }),
    /** Callbacks that have come due, soonest first, with the lead attached. */
    due: (limit = 50) =>
      request<{
        day: string;
        leads: Lead[];
        callbacks: { booked: number; due: number };
      }>(`/api/calls/due?limit=${limit}`),
    /** One lead's call state and every dial against it. */
    one: (placeId: string) =>
      request<{ state: CallState; history: CallLog[] }>(
        `/api/calls/${encodeURIComponent(placeId)}`,
      ),
    /** Record one dial. Two calls to the same business are two dials — that
     * is what the tally counts. `callbackAt` is required for `callback` and
     * ignored for the rest. */
    log: (
      placeId: string,
      outcome: CallOutcome,
      opts: { callbackAt?: string | null; note?: string } = {},
    ) =>
      request<CallState>(`/api/calls/${encodeURIComponent(placeId)}`, {
        method: "POST",
        body: JSON.stringify({
          outcome,
          callback_at: opts.callbackAt ?? null,
          note: opts.note ?? "",
        }),
      }),
    /** Take back the last call logged. One row, so pressing it twice walks
     * two calls back rather than clearing the history. */
    undo: (placeId: string) =>
      request<CallState>(`/api/calls/${encodeURIComponent(placeId)}/undo`, {
        method: "POST",
      }),
  },
  /**
   * The pinned note on a lead. Writes nothing else — no status, no queue, no
   * ledger, no CSV — which is what makes it safe to type anything into.
   */
  notes: {
    /** This lead's note, or null. */
    get: (placeId: string) =>
      request<{ note: LeadNote | null }>(
        `/api/notes/${encodeURIComponent(placeId)}`,
      ),
    /** Save it. An upsert — one note per lead, edited in place. An empty or
     * whitespace-only body clears it, because emptying the box has to mean
     * what it looks like it means. */
    save: (placeId: string, body: string) =>
      request<{ note: LeadNote | null }>(
        `/api/notes/${encodeURIComponent(placeId)}`,
        { method: "PUT", body: JSON.stringify({ body }) },
      ),
    /** Rub it out. Deletes the row, so the marker in the table goes too. */
    clear: (placeId: string) =>
      request<{ note: LeadNote | null }>(
        `/api/notes/${encodeURIComponent(placeId)}`,
        { method: "DELETE" },
      ),
  },
  replies: {
    /** Everything the Replies page opens with, in one request. */
    inbox: () => request<Inbox>("/api/replies/inbox"),
    /** Read a pasted reply. Writes nothing — it proposes, you decide. */
    classify: (text: string) =>
      request<Classification>("/api/replies/classify", {
        method: "POST",
        body: JSON.stringify({ text }),
      }),
  },
  queue: {
    /** Today's list as it stands. Builds nothing — an empty list means the
     * day hasn't been started, and that should be a decision. */
    today: () => request<Queue>("/api/queue/today"),
    /** Start the day, or top it back up to the cap. Idempotent: existing
     * items keep their position and their state. */
    build: () => request<Queue>("/api/queue/build", { method: "POST" }),
    /** Put one lead you picked yourself on today's list — the button in the
     * Leads table. Idempotent; a refusal is a 409 whose message is a sentence
     * about why that business must not be messaged. */
    add: (placeId: string) =>
      request<Queued>(`/api/queue/items/${encodeURIComponent(placeId)}`, {
        method: "POST",
      }),
    /** Take one lead back off today's list. Pending only. */
    remove: (placeId: string) =>
      request<Queue>(`/api/queue/items/${encodeURIComponent(placeId)}`, {
        method: "DELETE",
      }),
    /** Write messages for the next few pending items that have none. */
    drafts: (limit = 5, language?: LanguageKey) =>
      request<{
        drafted: number;
        failed: { place_id: string; error: string }[];
        remaining: number;
      }>("/api/queue/drafts", {
        method: "POST",
        body: JSON.stringify({ limit, language: language ?? null }),
      }),
    /** Throw away everything not yet sent and start again. */
    clear: () => request<Queue>("/api/queue/today", { method: "DELETE" }),
  },
  /**
   * The city list and each city's localities — `cities:` and `localities:`
   * in config.yaml, the same two blocks `run.py` reads.
   *
   * Every one of these returns the whole list back, so the page never has to
   * guess what the file now says: the reply is the new truth, read off disk
   * after the write.
   */
  places: {
    list: () => request<PlaceList>("/api/places"),
    /** Where the next few hundred leads are: localities configured against
     * leads found, per city and rolled up per state. */
    coverage: () => request<CoverageReport>("/api/places/coverage"),
    /** A state is required — see `Place.state`. On success, Gemini gets one
     * try at a starting locality list; `suggested` names what it added, or
     * is empty if the key is missing, the call failed, or it added nothing. */
    addCity: (city: string, state: string) =>
      request<PlaceList & { suggested: string[] }>("/api/places", {
        method: "POST",
        body: JSON.stringify({ city, state }),
      }),
    /** Off the list, not out of the database. The leads stay. */
    removeCity: (city: string) =>
      request<PlaceList>(`/api/places/${encodeURIComponent(city)}`, {
        method: "DELETE",
      }),
    /** Tag a city with its state, or change it — for one added before
     * `state` existed, or tagged wrong. */
    setState: (city: string, state: string) =>
      request<PlaceList>(`/api/places/${encodeURIComponent(city)}/state`, {
        method: "POST",
        body: JSON.stringify({ state }),
      }),
    /** Takes a list because filling a new city means pasting one. */
    addLocalities: (city: string, names: string[]) =>
      request<PlaceList & { added: string[]; skipped: string[] }>(
        `/api/places/${encodeURIComponent(city)}/localities`,
        { method: "POST", body: JSON.stringify({ names }) },
      ),
    removeLocality: (city: string, name: string) =>
      request<PlaceList>(
        `/api/places/${encodeURIComponent(city)}/localities?name=${encodeURIComponent(name)}`,
        { method: "DELETE" },
      ),
    /**
     * A whole researched state at once — a YAML file holding `cities:`,
     * `localities:` and `states:`, the same three blocks config.yaml has.
     *
     * `dryRun` returns the plan and writes nothing; it is the same planner
     * the write uses, so the preview is not a separate guess. The write is
     * one splice, one backup and one proof for the entire file — a refusal
     * leaves config.yaml exactly as it was.
     */
    importFile: (text: string, dryRun: boolean) =>
      request<Partial<PlaceList> & { plan: ImportPlan; applied: boolean }>(
        "/api/places/import",
        { method: "POST", body: JSON.stringify({ text, dry_run: dryRun }) },
      ),
  },
  runs: {
    /** Recent runs, newest first, plus the one still going if there is one. */
    history: (limit = 25) =>
      request<{ active: number | null; runs: Run[] }>(
        `/api/runs?limit=${limit}`,
      ),
    // A 409 here is a preflight refusal - a real sentence about what to fix,
    // not a failure. ApiError.message carries it.
    start: (body: RunRequest) =>
      request<Run>("/api/runs", { method: "POST", body: JSON.stringify(body) }),
    /** One run, for polling something short to its end without opening the
     * whole SSE stream. */
    one: (id: number) => request<Run>(`/api/runs/${id}`),
    /** Stops a run whether it has started or is still waiting its turn. */
    cancel: (id: number) =>
      request<Run>(`/api/runs/${id}/cancel`, { method: "POST" }),

    /** Sweep several cities, one after another, unattended.
     *
     * Still one scrape at a time — this changes who does the waiting, not
     * how many browsers Google sees. The first starts immediately; each
     * subsequent one is launched by the previous run's own thread. */
    queue: (body: QueueRunRequest) =>
      request<{ runs: Run[] }>("/api/runs/queue", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    /** What is waiting, and what is going right now. */
    pending: () =>
      request<{ active: number | null; pending: Run[] }>("/api/runs/queue"),
    /** Drop everything still waiting. The running scrape is left alone. */
    dropQueue: () =>
      request<{ cancelled: number }>("/api/runs/queue", { method: "DELETE" }),
    /** Start the queue moving after a server restart. Nothing auto-starts on
     * boot — `uvicorn --reload` would relaunch a scrape on every file save. */
    resume: () =>
      request<{ started: Run | null; pending: Run[] }>(
        "/api/runs/queue/resume",
        { method: "POST" },
      ),
  },
};

/** The command this form will run, written the way you'd type it. Shown under
 * the form because the promise of the whole page is that it shells out to
 * exactly this - and because it's the thing to paste if the UI ever won't. */
export function commandLine(r: RunRequest): string {
  const quote = (s: string) => (/[\s&]/.test(s) ? `"${s}"` : s);
  const parts = ["python run.py", `--city ${quote(r.city || "…")}`];
  if (r.all_categories) parts.push("--all-categories");
  else parts.push(...r.categories.map((c) => `--category ${quote(c)}`));
  if (r.refresh) parts.push("--refresh");
  if (r.limit) parts.push(`--limit ${r.limit}`);
  if (r.no_website_check) parts.push("--no-website-check");
  return parts.join(" ");
}
