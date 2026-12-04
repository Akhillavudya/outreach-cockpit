import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CityPicker } from "@/components/CityPicker";
import { LocalityEditor } from "@/components/LocalityEditor";
import { PlacesImport } from "@/components/PlacesImport";
import { RunConsole } from "@/components/RunConsole";
import { StatePicker } from "@/components/StatePicker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import { Check, Chip, Field, NumberInput } from "@/components/ui/controls";
import {
  api,
  commandLine,
  type Coverage,
  type CoverageReport,
  type Place,
  type Run,
  type RunRequest,
} from "@/lib/api";
import { day, RUN_TONE } from "@/lib/leads";
import { elapsed, when } from "@/lib/format";
import { useMeta } from "@/lib/useMeta";
import { usePlaces } from "@/lib/usePlaces";
import { useRunStream } from "@/lib/useRunStream";
import { cn } from "@/lib/utils";

/**
 * What a city's coverage is telling you to do next.
 *
 * Deliberately a verdict rather than a number. Devarakonda has 6 leads across
 * 1 locality and Shillong has 219 across 24 — the counts alone make both look
 * like the same kind of thin, when one is finished and the other has barely
 * started. Brass is the project's colour for "worth your attention", so it
 * goes on the cities with room left rather than on the ones already worked.
 */
function verdict(c: Coverage): { label: string; tone: "signal" | "jade" | "neutral" } {
  if (c.unconfigured)
    return { label: "not in config.yaml", tone: "neutral" };
  if (!c.localities)
    return { label: "no localities — add some", tone: "signal" };
  if (!c.sweeps) return { label: "never swept", tone: "signal" };
  // Localities configured but never seen on a lead: the sweep did not reach
  // them, or they came back empty. Either way there is room here.
  if (c.areas_seen < c.localities)
    return { label: `${c.localities - c.areas_seen} localities unswept`, tone: "signal" };
  if ((c.per_locality ?? 0) < 5)
    return { label: "thin — more localities", tone: "signal" };
  return { label: "well covered", tone: "jade" };
}

/**
 * Where the next few hundred leads are.
 *
 * The Generate page already shows a lead count per city. A count cannot say
 * whether a city is exhausted or barely begun, and that is the difference
 * between the next 500 leads being easy and being impossible.
 */
function CoverageTable({
  report,
  onSweep,
  busy,
}: {
  report: CoverageReport;
  /** Queue every city in a state, worked one after another. */
  onSweep: (state: string) => void;
  busy: boolean;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[46rem] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-line text-left">
            {["city", "state", "localities", "swept", "leads", "per locality",
              "last sweep", "verdict"].map((h, i) => (
              <th
                key={h}
                className={cn(
                  "px-3 py-2 font-mono text-[11px] font-medium tracking-[0.09em]",
                  "text-faint uppercase",
                  i >= 2 && i <= 5 && "text-right",
                )}
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {report.cities.map((c) => {
            const v = verdict(c);
            return (
              <tr key={c.city} className="border-b border-line/60 last:border-0">
                <td className="px-3 py-1.5 text-ink">{c.city}</td>
                <td className="px-3 py-1.5 text-dim">
                  {c.state ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onSweep(c.state as string)}
                      title={`Queue every city in ${c.state}, one after another`}
                      className="min-h-11 text-left underline decoration-dotted
                                 underline-offset-4 hover:text-signal
                                 disabled:pointer-events-none disabled:opacity-50"
                    >
                      {c.state}
                    </button>
                  ) : (
                    <span className="text-faint">untagged</span>
                  )}
                </td>
                <td className="px-3 py-1.5 text-right font-mono text-[12px] tabular">
                  <span className={c.localities ? "text-ink" : "text-signal"}>
                    {c.localities}
                  </span>
                </td>
                <td className="px-3 py-1.5 text-right font-mono text-[12px] tabular text-dim">
                  {c.areas_seen}
                </td>
                <td className="px-3 py-1.5 text-right font-mono text-[12px] tabular text-ink">
                  {c.leads}
                </td>
                <td className="px-3 py-1.5 text-right font-mono text-[12px] tabular text-dim">
                  {c.per_locality ?? "—"}
                </td>
                <td className="px-3 py-1.5 font-mono text-[12px] tabular text-faint">
                  {c.last_swept_at ? day(c.last_swept_at.slice(0, 10)) : "never"}
                </td>
                <td className="px-3 py-1.5">
                  <Badge tone={v.tone}>{v.label}</Badge>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function categoriesOf(run: Run): string {
  // A rebuild stores no categories, because it worked all of them and naming
  // one would be a lie about what produced the workbook.
  if (run.rebuild) return "workbook rebuild";
  return run.categories.includes("*")
    ? "all categories"
    : run.categories.join(", ") || "—";
}

/** The last 25 runs. Clicking one loads its log - the files under data/runs/
 * outlive the process, so a run from last week still opens. */
function History({
  runs,
  watching,
  onOpen,
}: {
  runs: Run[];
  watching: number | null;
  onOpen: (id: number) => void;
}) {
  if (!runs.length) {
    return (
      <p className="px-4 py-3 text-[13px] text-faint">
        No runs yet. The first one you start from this page lands here.
      </p>
    );
  }

  return (
    // The table is wider than a phone. It scrolls inside this box; the page
    // itself never scrolls sideways.
    <div className="overflow-x-auto">
      <table className="w-full min-w-[42rem] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-line text-left">
            {["run", "started", "city", "categories", "new", "refreshed",
              "on list", "localities", "took", ""].map((h, i) => (
              <th
                key={h || i}
                className={cn(
                  "px-3 py-2 font-mono text-[11px] font-medium tracking-[0.09em]",
                  "text-faint uppercase",
                  i >= 4 && i <= 7 && "text-right",
                )}
              >
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr
              key={run.id}
              className={cn(
                "border-b border-line/60 last:border-0",
                watching === run.id && "bg-raised/50",
              )}
            >
              <td className="px-3 py-1.5">
                <button
                  type="button"
                  onClick={() => onOpen(run.id)}
                  aria-label={`Open the log for run ${run.id}`}
                  className="min-h-11 font-mono text-[13px] text-signal underline
                             decoration-dotted underline-offset-4 hover:text-ink"
                >
                  #{run.id}
                </button>
              </td>
              <td className="px-3 py-1.5 font-mono text-[12px] tabular text-dim">
                {when(run.started_at)}
              </td>
              <td className="px-3 py-1.5 text-dim">{run.city}</td>
              <td className="max-w-[16rem] truncate px-3 py-1.5 text-dim"
                  title={categoriesOf(run)}>
                {categoriesOf(run)}
              </td>
              {[run.leads_new, run.leads_updated, run.on_list].map((n, i) => (
                <td
                  key={i}
                  className="px-3 py-1.5 text-right font-mono text-[12px] tabular"
                >
                  <span className={n ? "text-ink" : "text-faint"}>
                    {n ?? "—"}
                  </span>
                </td>
              ))}
              {/* Which localities this run actually searched. A sweep that
                  died at 14 of 24 used to leave the log as the only record
                  of which ten never ran. Zero is normal for a city-wide run
                  or one served entirely from cache — neither prints a
                  per-locality line to read this off. */}
              <td
                className="px-3 py-1.5 text-right font-mono text-[12px] tabular"
                title={
                  run.localities_done.length
                    ? run.localities_done.join(", ")
                    : undefined
                }
              >
                <span
                  className={
                    run.localities_done.length ? "text-ink" : "text-faint"
                  }
                >
                  {run.localities_done.length || "—"}
                </span>
              </td>
              <td className="px-3 py-1.5 font-mono text-[12px] tabular text-faint">
                {run.finished_at ? elapsed(run.started_at, run.finished_at) : "—"}
              </td>
              <td className="px-3 py-1.5">
                <Badge tone={RUN_TONE[run.status]}>{run.status}</Badge>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One city added before `states:` existed - not lost, just not grouped
 * under a state in the picker yet. A compact inline tag-it, rather than
 * routing back through the main city field for something that's a one-line
 * edit either way. */
function UntaggedCity({
  place,
  states,
  busy,
  onSet,
}: {
  place: Place;
  states: string[];
  busy: boolean;
  onSet: (state: string) => void;
}) {
  const [state, setState] = useState("");
  const id = `untagged-${place.city}`;
  return (
    <div className="flex flex-wrap items-center gap-2 py-1.5">
      <span className="min-w-0 flex-1 truncate text-[13px] text-dim">
        {place.city}
      </span>
      <div className="w-48">
        <StatePicker
          id={id}
          value={state}
          options={states.map((name) => ({ name, cities: 0 }))}
          disabled={busy}
          onPick={setState}
        />
      </div>
      <Button size="sm" disabled={!state || busy} onClick={() => onSet(state)}>
        Save
      </Button>
    </div>
  );
}

/**
 * Start a scrape and watch it.
 *
 * The form builds a command line and the backend runs exactly that. What you
 * see under the form is the command, verbatim - so nothing about this page is
 * a black box, and if it ever misbehaves you can paste the line into a
 * terminal and get the identical run.
 */
export function Generate() {
  const { meta, reload: reloadMeta } = useMeta();
  // The city list comes from here rather than from /api/meta, because this
  // page can change it. Both read the same two blocks of config.yaml; meta is
  // told to re-read whenever one of them is written.
  const places = usePlaces(reloadMeta);

  const [state, setSelectedState] = useState("");
  const [city, setCity] = useState("");
  const [editingPlace, setEditingPlace] = useState(false);
  const [cats, setCats] = useState<string[]>([]);
  const [all, setAll] = useState(false);
  const [refresh, setRefresh] = useState(false);
  const [skipWeb, setSkipWeb] = useState(false);
  const [limit, setLimit] = useState("");

  const [runs, setRuns] = useState<Run[]>([]);
  const [pending, setPending] = useState<Run[]>([]);
  const [coverage, setCoverage] = useState<CoverageReport | null>(null);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [watching, setWatching] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const { lines, run, connected, next } = useRunStream(watching);
  const settled = useRef<number | null>(null);

  const loadHistory = useCallback(async () => {
    const { active, runs } = await api.runs.history(25);
    setActiveId(active);
    setRuns(runs);
    // Not fatal if it fails - the queue panel disappearing is better than the
    // history refusing to load because of it.
    api.runs.pending().then((q) => setPending(q.pending)).catch(() => {});
    return active;
  }, []);

  const loadCoverage = useCallback(() => {
    api.places.coverage().then(setCoverage).catch(() => setCoverage(null));
  }, []);

  useEffect(loadCoverage, [loadCoverage]);

  // On arrival: if a scrape is already going - because you refreshed the page,
  // or started it and went to make tea - reattach to it rather than showing an
  // empty form as though nothing were happening.
  useEffect(() => {
    loadHistory()
      .then((active) => setWatching((w) => w ?? active))
      .catch((e: Error) => setError(e.message));
  }, [loadHistory]);

  // On first load: default to the city you have scraped most, falling back
  // to the first one configured, and the state field follows it - opening on
  // the state that city is actually under rather than an empty picker.
  // Guessing here is safe: it is one dropdown away from wrong. Gated to run
  // once - after that, an empty city is what picking a state with nothing in
  // it yet looks like, and re-running this on every change would stomp that
  // intentional choice back to the default the moment it's made.
  const list = places.places;
  const initialized = useRef(false);
  useEffect(() => {
    if (!list || initialized.current) return;
    initialized.current = true;
    const seen = meta?.scraped?.[0]?.city;
    const known = seen && list.some((p) => p.city === seen);
    const next = known ? (seen as string) : (list[0]?.city ?? "");
    setCity(next);
    setSelectedState(list.find((p) => p.city === next)?.state ?? "");
  }, [list, meta]);

  // The selection going stale - the city you were looking at got removed
  // from config.yaml, here or from another tab - moves the form to a real
  // one rather than sitting on a name that no longer exists. Only when
  // `city` is non-empty, so it never fights the case above.
  useEffect(() => {
    if (!list || !city || list.some((p) => p.city === city)) return;
    const seen = meta?.scraped?.[0]?.city;
    const known = seen && list.some((p) => p.city === seen);
    const next = known ? (seen as string) : (list[0]?.city ?? "");
    setCity(next);
    setSelectedState(list.find((p) => p.city === next)?.state ?? "");
  }, [list, meta, city]);

  // Cities not yet tagged with a state - added before this field existed.
  // Still real, still scrapeable; just not grouped in the picker below until
  // someone says which state they're in.
  const untagged = useMemo(() => (list ?? []).filter((p) => !p.state), [list]);

  const stateOptions = useMemo(
    () =>
      places.states.map((name) => ({
        name,
        cities: (list ?? []).filter((p) => p.state === name).length,
      })),
    [places.states, list],
  );

  const citiesInState = useMemo(
    () => (list ?? []).filter((p) => p.state === state),
    [list, state],
  );

  /** Changing the state changes what "the city" can mean - land on the first
   * city under it, or on nothing if it doesn't have one yet. */
  function pickState(next: string) {
    setSelectedState(next);
    const inState = (list ?? []).filter((p) => p.state === next);
    setCity(inState[0]?.city ?? "");
    setEditingPlace(false);
  }

  // A finished run changes the lead counts everywhere, and the history row for
  // it is still marked `running` until we refetch.
  useEffect(() => {
    if (!run || run.status === "running" || settled.current === run.id) return;
    settled.current = run.id;
    setActiveId((a) => (a === run.id ? null : a));
    loadHistory().catch(() => {});
    loadCoverage();
    reloadMeta();
  }, [run, loadHistory, loadCoverage, reloadMeta]);

  // A queued city started the moment the one you were watching finished.
  // Follow it, or a state sweep goes quiet after its first city and looks
  // like it stopped.
  useEffect(() => {
    if (next == null) return;
    setActiveId(next);
    setWatching(next);
  }, [next]);

  const request: RunRequest = {
    city,
    categories: cats,
    all_categories: all,
    refresh,
    limit: limit ? Number(limit) : null,
    no_website_check: skipWeb,
  };

  const busy = activeId !== null;
  const ready = Boolean(city) && (all || cats.length > 0) && !busy && !starting;
  const selected = list?.find((p) => p.city === city) ?? null;

  /** Add a city that wasn't on the list, select it, and open its localities.
   * Opening them is not a flourish: Gemini gets one try at seeding the list
   * on the way in, but it can be wrong or empty, and this is where you'd
   * see and fix that before the first scrape rather than after it. */
  async function addCity(name: string) {
    if (!state) return;   // the city field is disabled without one; belt and braces
    // Collapsed the same way the server collapses it, so the selection
    // matches the name that gets written.
    const tidy = name.trim().replace(/\s+/g, " ");
    if (await places.addCity(tidy, state)) {
      setCity(tidy);
      setEditingPlace(true);
    }
  }

  async function start() {
    setError(null);
    setStarting(true);
    try {
      const started = await api.runs.start(request);
      settled.current = null;
      setActiveId(started.id);
      setWatching(started.id);
      loadHistory().catch(() => {});
    } catch (e) {
      // A 409 here is the preflight talking: workbook open in Excel, a run
      // already going, a category that isn't in config.yaml. It is the most
      // useful sentence on the page when it appears.
      setError((e as Error).message);
    } finally {
      setStarting(false);
    }
  }

  async function cancel() {
    if (activeId === null) return;
    try {
      await api.runs.cancel(activeId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /**
   * Queue every city in a state, worked one after another.
   *
   * Still one scrape at a time — this changes who does the waiting. Nine
   * cities used to mean nine runs of tens of minutes each, every one needing
   * someone at the keyboard to start the next.
   */
  async function sweepState(target: string) {
    setError(null);
    setStarting(true);
    try {
      const { runs: queued } = await api.runs.queue({
        cities: [],
        state: target,
        categories: cats,
        all_categories: all,
        refresh,
        limit: limit ? Number(limit) : null,
        no_website_check: skipWeb,
      });
      settled.current = null;
      const first = queued.find((r) => r.status === "running") ?? queued[0];
      if (first) {
        setActiveId(first.id);
        setWatching(first.id);
      }
      loadHistory().catch(() => {});
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStarting(false);
    }
  }

  /** Drop everything still waiting. The running scrape is left alone — that
   * is mid-page-load somewhere and stopping it is a separate decision. */
  async function dropQueue() {
    try {
      await api.runs.dropQueue();
      loadHistory().catch(() => {});
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /** Start a queue that outlived a server restart. Nothing auto-starts on
   * boot: `uvicorn --reload` restarts on every file save. */
  async function resumeQueue() {
    setError(null);
    try {
      const { started } = await api.runs.resume();
      if (started) {
        settled.current = null;
        setActiveId(started.id);
        setWatching(started.id);
      }
      loadHistory().catch(() => {});
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function toggle(name: string) {
    setCats((prev) =>
      prev.includes(name) ? prev.filter((c) => c !== name) : [...prev, name],
    );
  }

  return (
    <section className="max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Generate</h1>
        <p className="mt-1.5 text-dim">
          Scrape a city by category. This runs{" "}
          <code className="font-mono text-[13px] text-signal">run.py</code> as a
          subprocess — the same command, the same database, the same workbook.
        </p>
      </div>

      <Card>
        <CardHead
          title="new run"
          aside={
            busy ? (
              <span className="font-mono text-[11px] text-signal">
                run #{activeId} is going
              </span>
            ) : undefined
          }
        />
        <CardBody className="space-y-5">
          <div className="space-y-3">
            <div className="grid gap-4 sm:grid-cols-[minmax(0,13rem)_minmax(0,13rem)_minmax(0,9rem)]">
              <Field
                label="state"
                htmlFor="state"
                hint="which state are you generating leads in"
              >
                <StatePicker
                  id="state"
                  value={state}
                  options={stateOptions}
                  disabled={busy}
                  onPick={pickState}
                />
              </Field>

              <Field
                label="city"
                htmlFor="city"
                hint={
                  state
                    ? "type to search, or type a new one to add it"
                    : "pick a state first"
                }
              >
                <CityPicker
                  id="city"
                  value={city}
                  places={citiesInState}
                  disabled={busy || !state}
                  busy={places.loading || places.busy}
                  onPick={setCity}
                  onAdd={addCity}
                />
              </Field>

              <Field
                label="limit"
                htmlFor="limit"
                hint="per category, this run"
              >
                <NumberInput
                  id="limit"
                  min={1}
                  max={2000}
                  value={limit}
                  disabled={busy}
                  placeholder="config"
                  onChange={(e) => setLimit(e.target.value)}
                />
              </Field>
            </div>

            {untagged.length > 0 && (
              <div className="rounded-[4px] border border-line bg-base/40 px-3 py-2.5">
                <p className="text-[12px] text-faint">
                  {untagged.length === 1 ? "This city was" : "These cities were"}{" "}
                  added before state grouping existed, so {untagged.length === 1 ? "it isn't" : "they aren't"}{" "}
                  listed under a state yet — still real, still scrapeable, just tag {untagged.length === 1 ? "it" : "them"} to see {untagged.length === 1 ? "it" : "them"} in the picker above.
                </p>
                <div className="mt-1.5 divide-y divide-line/60">
                  {untagged.map((p) => (
                    <UntaggedCity
                      key={p.city}
                      place={p}
                      states={places.states}
                      busy={places.busy}
                      onSet={(s) => places.setState(p.city, s)}
                    />
                  ))}
                </div>
              </div>
            )}

            {selected && (
              <>
                <button
                  type="button"
                  aria-expanded={editingPlace}
                  aria-controls="localities"
                  onClick={() => setEditingPlace((open) => !open)}
                  className="inline-flex min-h-11 items-center gap-2 text-[13px]
                             text-dim underline decoration-dotted underline-offset-4
                             hover:text-ink"
                >
                  <span aria-hidden className="font-mono text-[11px] text-faint">
                    {editingPlace ? "▾" : "▸"}
                  </span>
                  {selected.localities.length
                    ? `${selected.localities.length} localities in ${selected.city}`
                    : `${selected.city} has no localities — one city-wide search`}
                </button>

                {editingPlace && (
                  <div id="localities">
                    <LocalityEditor
                      place={selected}
                      disabled={busy}
                      busy={places.busy}
                      onAdd={(names) => places.addLocalities(selected.city, names)}
                      onRemove={(name) =>
                        places.removeLocality(selected.city, name)
                      }
                      onRemoveCity={() => places.removeCity(selected.city)}
                    />
                  </div>
                )}
              </>
            )}

            {places.error && (
              <p
                role="alert"
                className="rounded-[4px] border border-alarm/40 bg-alarm/10 px-3 py-2.5
                           text-[13px] text-alarm"
              >
                {places.error}
              </p>
            )}
            {places.skipped.length > 0 && (
              <p className="text-[12px] text-faint">
                Already listed, so left alone: {places.skipped.join(", ")}.
              </p>
            )}
            {places.suggested.length > 0 && (
              <p className="text-[12px] text-faint">
                <span className="text-signal">Gemini suggested</span>{" "}
                {places.suggested.length} localit{places.suggested.length === 1 ? "y" : "ies"}:{" "}
                {places.suggested.join(", ")} — edit below if any are wrong.
              </p>
            )}
          </div>

          <fieldset disabled={busy} className="min-w-0">
            <legend className="eyebrow">categories</legend>
            <div className="mt-2 flex flex-wrap gap-2">
              <Chip
                label="All categories"
                pressed={all}
                onClick={() => setAll((a) => !a)}
              />
              <span aria-hidden className="mx-1 my-2 w-px bg-line" />
              {meta?.categories.map((c) => (
                <Chip
                  key={c}
                  label={c}
                  pressed={!all && cats.includes(c)}
                  disabled={all}
                  onClick={() => toggle(c)}
                />
              ))}
            </div>
            {all && (
              <p className="mt-2 text-[12px] text-faint">
                All {meta?.categories.length} categories, one after another.
                That is a long run — a limit keeps it honest.
              </p>
            )}
          </fieldset>

          <fieldset disabled={busy} className="flex flex-wrap gap-x-6">
            <legend className="eyebrow">options</legend>
            <Check
              id="refresh"
              label="re-scrape"
              hint="ignore the cache"
              checked={refresh}
              onChange={setRefresh}
            />
            {/* Safe to tick: store.py preserves web_status when a run doesn't
                set it, so skipping the check leaves existing grades alone
                rather than blanking them. */}
            <Check
              id="nocheck"
              label="skip the website check"
              hint="much faster; keeps existing grades"
              checked={skipWeb}
              onChange={setSkipWeb}
            />
          </fieldset>

          <div>
            <p className="eyebrow">command</p>
            <pre className="mt-1.5 overflow-x-auto rounded-[4px] border border-line bg-base px-3 py-2.5">
              <code className="font-mono text-[12px] text-dim">
                {commandLine(request)}
              </code>
            </pre>
          </div>

          {error && (
            <p
              role="alert"
              className="rounded-[4px] border border-alarm/40 bg-alarm/10 px-3 py-2.5
                         text-[13px] text-alarm"
            >
              {error}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Button variant="primary" disabled={!ready} onClick={start}>
              {starting ? "starting…" : "Start run"}
            </Button>

            {/* The same categories, every city in the state, one after
                another. Enabled while a run is going, unlike Start — the
                whole point is that you no longer have to be here when the
                current one ends. */}
            {state && citiesInState.length > 1 && (
              <Button
                disabled={(!all && cats.length === 0) || starting}
                onClick={() => sweepState(state)}
                title={`Queue all ${citiesInState.length} cities in ${state}`}
              >
                Sweep all of {state} ({citiesInState.length})
              </Button>
            )}

            {busy && (
              <span className="text-[13px] text-dim">
                One scrape at a time — Google blocks parallel sweeps. Queue the
                rest and they start as this one ends.
              </span>
            )}
          </div>
        </CardBody>
      </Card>

      {pending.length > 0 && (
        <Card>
          <CardHead
            title="waiting"
            aside={
              <span className="font-mono text-[11px] tabular text-faint">
                {pending.length} queued
              </span>
            }
          />
          <CardBody className="space-y-3">
            <ol className="divide-y divide-line/60">
              {pending.map((r, i) => (
                <li
                  key={r.id}
                  className="flex min-h-11 items-center gap-3 py-1.5 text-[13px]"
                >
                  <span className="w-6 shrink-0 font-mono text-[11px] tabular text-faint">
                    {i + 1}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-ink">
                    {r.city}
                  </span>
                  <span className="hidden shrink-0 truncate text-[12px] text-faint sm:block">
                    {categoriesOf(r)}
                  </span>
                  <button
                    type="button"
                    onClick={() => api.runs.cancel(r.id).then(loadHistory).catch(
                      (e: Error) => setError(e.message),
                    )}
                    aria-label={`Drop ${r.city} from the queue`}
                    className="flex size-11 shrink-0 items-center justify-center
                               font-mono text-[13px] text-faint hover:text-alarm"
                  >
                    ✕
                  </button>
                </li>
              ))}
            </ol>
            <div className="flex flex-wrap items-center gap-3">
              {/* A queue that outlived a restart has nothing driving it: the
                  process that would have started the next city is gone. */}
              {!busy && (
                <Button size="sm" variant="primary" onClick={resumeQueue}>
                  Start the queue
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={dropQueue}>
                Drop all {pending.length}
              </Button>
              <span className="text-[12px] text-faint">
                {busy
                  ? "Each starts as the one before it finishes. Nobody needs to be here."
                  : "Nothing is running. Queued cities wait for you to say go — a server restart would otherwise relaunch a scrape on every file save."}
              </span>
            </div>
          </CardBody>
        </Card>
      )}

      {watching !== null && run && (
        <>
          {busy && watching !== activeId && (
            <p className="flex items-center gap-3 text-[13px] text-dim">
              Run #{activeId} is still going.
              <Button size="sm" onClick={() => setWatching(activeId)}>
                Back to it
              </Button>
            </p>
          )}
          <RunConsole
            run={run}
            lines={lines}
            connected={connected}
            onCancel={run.id === activeId ? cancel : undefined}
          />
        </>
      )}

      {/* Sits with coverage rather than with the run form: both answer "where
          am I working", one by saying what is thin and the other by adding
          somewhere new. The city field above stays the way to add the one
          city you thought of just now. */}
      <PlacesImport
        onImported={() => {
          void places.reload();
          loadCoverage();
          reloadMeta();
        }}
      />

      {coverage && coverage.cities.length > 0 && (
        <Card>
          <CardHead
            title="coverage"
            aside={
              <span className="font-mono text-[11px] tabular text-faint">
                {coverage.states.length} state
                {coverage.states.length === 1 ? "" : "s"} ·{" "}
                {coverage.cities.length} cities
              </span>
            }
          />
          <p className="border-b border-line px-4 py-2.5 text-[12px] text-faint">
            A lead count says how much you have. This says where the next few
            hundred are — a city with one locality configured and a city that
            has been swept twenty-four localities deep both look thin until you
            put the two numbers side by side. Click a state to queue every city
            in it.
          </p>
          <CoverageTable
            report={coverage}
            onSweep={sweepState}
            busy={starting || (!all && cats.length === 0)}
          />
          {coverage.untagged.length > 0 && (
            <p className="border-t border-line px-4 py-2.5 text-[12px] text-faint">
              No state tagged, so they can&rsquo;t be swept as a group:{" "}
              {coverage.untagged.join(", ")}. Tag them at the top of this page.
            </p>
          )}
        </Card>
      )}

      <Card>
        <CardHead
          title="history"
          aside={
            <span className="font-mono text-[11px] text-faint">
              {runs.length ? `last ${runs.length}` : ""}
            </span>
          }
        />
        <History runs={runs} watching={watching} onOpen={setWatching} />
      </Card>
    </section>
  );
}
