import { useCallback, useEffect, useMemo, useState } from "react";
import { NavLink, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { LeadDrawer } from "@/components/LeadDrawer";
import { LeadTable } from "@/components/LeadTable";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Check, Select } from "@/components/ui/controls";
import {
  api,
  SORTS,
  type CityNode,
  type Lead,
  type LeadPage,
  type LeadTree,
} from "@/lib/api";
import { STATUS_LABEL } from "@/lib/leads";
import { cn } from "@/lib/utils";

// One request covers any city in this database twice over; the button below
// the table exists for the day that stops being true.
const PAGE_SIZE = 500;

const WEB_FILTERS = [
  { value: "", label: "any web presence" },
  { value: "prospect", label: "prospects only" },
  { value: "has_site", label: "has a real site" },
  { value: "None", label: "no site" },
  { value: "Social Only", label: "social only" },
  { value: "Dead Site", label: "dead site" },
  { value: "Free Builder", label: "free builder" },
];

/** What the phone last said. `uncalled` first because it is the list you
 * actually work down — the businesses nobody has rung yet. */
const CALL_FILTERS = [
  { value: "", label: "any call state" },
  { value: "uncalled", label: "not called yet" },
  { value: "due", label: "callback due" },
  { value: "callback", label: "callback booked" },
  { value: "permission", label: "said yes to whatsapp" },
  { value: "not_picked", label: "not picked" },
  { value: "not_interested", label: "not interested" },
  { value: "called", label: "called at all" },
];

const STATUS_FILTERS = [
  { value: "", label: "any status" },
  ...(["new", "queued", "sent", "replied", "won", "cold", "dnc"] as const).map(
    (s) => ({ value: s, label: STATUS_LABEL[s] }),
  ),
];

/** `24 of 109` while filtered, plain `109` otherwise. */
function count(shown: number, total: number): string {
  return shown === total ? `${total}` : `${shown} of ${total}`;
}

/** Real links, not ARIA tabs: each one is a URL you can bookmark, and
 * NavLink already announces the current one with aria-current. */
function Tabs({
  cities,
  active,
  keep,
}: {
  cities: CityNode[];
  active: string;
  /** Filters follow you across cities — looking for prospects in one place
   * usually means looking for prospects in the next. The open lead does not:
   * it belongs to the city you are leaving. */
  keep: string;
}) {
  return (
    <nav
      aria-label="Cities"
      className="-mb-px flex gap-1 overflow-x-auto border-b border-line
                 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
    >
      {cities.map((c) => {
        const current = c.city === active;
        return (
          <NavLink
            key={c.city}
            to={`/leads/${encodeURIComponent(c.city)}${keep && `?${keep}`}`}
            className={cn(
              "flex min-h-11 shrink-0 items-center gap-2 border-b-2 px-3.5 text-[13px]",
              "transition-colors duration-100",
              current
                ? "border-signal text-ink"
                : "border-transparent text-dim hover:text-ink",
            )}
          >
            {c.city}
            <span
              className={cn(
                "font-mono text-[11px] tabular",
                current ? "text-signal" : "text-faint",
              )}
            >
              {c.total}
            </span>
          </NavLink>
        );
      })}
    </nav>
  );
}

/**
 * Every lead, city by city and then category by category.
 *
 * The city lives in the path and the filters live in the query string, so a
 * view you have narrowed down is a URL you can keep — including which lead is
 * open. Reload it tomorrow and you are looking at the same thing.
 */
export function Leads() {
  const { city: cityParam } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();

  const [tree, setTree] = useState<LeadTree | null>(null);
  const [page, setPage] = useState<LeadPage | null>(null);
  const [extra, setExtra] = useState<Lead[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  // Who is already on today's queue, so the button in each row can say so
  // rather than offer to put them there a second time.
  const [onToday, setOnToday] = useState<Set<string>>(new Set());
  // Bumped after a queue, archive or delete so the fetch effect below re-runs
  // without duplicating its filter-reading logic.
  const [reloadKey, setReloadKey] = useState(0);

  const web = params.get("web") ?? "";
  // Narrows the city tabs rather than replacing them. The page is built
  // around one city at a time — its sections are that city's categories —
  // and a state is a group of cities, not a bigger city. With nine cities the
  // strip is readable; with sixty, from `states:`, it is not.
  const state = params.get("state") ?? "";
  const status = params.get("status") ?? "";
  const call = params.get("call") ?? "";
  const sort = params.get("sort") ?? "priority";
  const q = params.get("q") ?? "";
  const archived = params.get("archived") === "1";
  const openId = params.get("lead");

  // Typing is local and instant; the request waits until you stop.
  const [typed, setTyped] = useState(q);
  useEffect(() => setTyped(q), [q]);

  const patch = useCallback(
    (changes: Record<string, string>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [key, value] of Object.entries(changes)) {
            if (value) next.set(key, value);
            else next.delete(key);
          }
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  useEffect(() => {
    if (typed === q) return;
    const t = setTimeout(() => patch({ q: typed }), 250);
    return () => clearTimeout(t);
  }, [typed, q, patch]);

  const reloadTree = useCallback(() => {
    api.leads
      .tree()
      .then(setTree)
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(reloadTree, [reloadTree]);

  /** Today's list, for the queue button's `✓ on today's list`. A failure here
   * is not worth an error banner: the button still works, it just can't say
   * a lead is already there — and the server refuses a duplicate anyway. */
  const reloadQueue = useCallback(() => {
    api.queue
      .today()
      .then((q) => setOnToday(new Set(q.items.map((i) => i.lead.place_id))))
      .catch(() => setOnToday(new Set()));
  }, []);

  useEffect(reloadQueue, [reloadQueue]);

  /** Called after a queue, archive or delete so the table and the section
   * counts both catch up with what the database now says. */
  const refresh = useCallback(() => {
    reloadTree();
    reloadQueue();
    setReloadKey((k) => k + 1);
  }, [reloadTree, reloadQueue]);

  // The cities the tab strip offers. Filtered by state when one is picked;
  // a city with no state tagged is left out of a state view rather than
  // guessed at — the Generate page is where that gets fixed.
  const shown = useMemo(() => {
    if (!tree?.cities.length) return [];
    if (!state) return tree.cities;
    return tree.cities.filter((c) => c.state === state);
  }, [tree, state]);

  // The city in the URL wins, as long as the state filter still shows it;
  // otherwise the biggest one that is shown. Matched case-insensitively so a
  // hand-typed /leads/shillong still lands.
  const city = useMemo(() => {
    if (!shown.length) return null;
    const wanted = cityParam?.toLowerCase();
    return shown.find((c) => c.city.toLowerCase() === wanted) ?? shown[0];
  }, [shown, cityParam]);

  // Normalise the URL once, so the tab highlight and the path agree.
  useEffect(() => {
    if (!city || city.city === cityParam) return;
    const qs = params.toString();
    navigate(`/leads/${encodeURIComponent(city.city)}${qs && `?${qs}`}`, {
      replace: true,
    });
  }, [city, cityParam, navigate, params]);

  useEffect(() => {
    if (!city) return;
    let live = true;
    setLoading(true);
    setExtra([]);
    api.leads
      .list({
        city: city.city,
        web: web || undefined,
        status: status || undefined,
        call: call || undefined,
        q: q || undefined,
        archived: archived || undefined,
        sort,
        per_page: PAGE_SIZE,
      })
      .then((p) => {
        if (!live) return;
        setPage(p);
        setError(null);
      })
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [city, web, status, call, q, archived, sort, reloadKey]);

  const leads = useMemo(
    () => [...(page?.leads ?? []), ...extra],
    [page, extra],
  );

  // Sections follow the tree's order — biggest category first — so they don't
  // reshuffle when a filter empties one out.
  const sections = useMemo(() => {
    if (!city) return [];
    const grouped = new Map<string, Lead[]>();
    for (const lead of leads) {
      const key = lead.category || "Uncategorised";
      const bucket = grouped.get(key);
      if (bucket) bucket.push(lead);
      else grouped.set(key, [lead]);
    }
    const known = city.categories.map((c) => ({
      ...c,
      leads: grouped.get(c.name) ?? [],
    }));
    // A category in the results but not in the tree would mean the two
    // queries disagree. Show it rather than swallow it.
    const strays = [...grouped.entries()]
      .filter(([name]) => !city.categories.some((c) => c.name === name))
      .map(([name, rows]) => ({
        name,
        total: rows.length,
        prospects: rows.filter((r) => r.is_prospect).length,
        contactable: 0,
        touched: 0,
        leads: rows,
      }));
    return [...known, ...strays];
  }, [city, leads]);

  const filtered = Boolean(web || status || call || q || archived || state);
  const more = page ? leads.length < page.total : false;

  /** The query string without the open lead - what a city tab carries over. */
  const filterQuery = useMemo(() => {
    const next = new URLSearchParams(params);
    next.delete("lead");
    return next.toString();
  }, [params]);

  async function loadMore() {
    if (!city || !page) return;
    const next = await api.leads.list({
      city: city.city,
      web: web || undefined,
      status: status || undefined,
      call: call || undefined,
      q: q || undefined,
      archived: archived || undefined,
      sort,
      per_page: PAGE_SIZE,
      page: Math.floor(leads.length / PAGE_SIZE) + 1,
    });
    setExtra((prev) => [...prev, ...next.leads]);
  }

  function toggle(name: string) {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  function closeDrawer() {
    const target = openId;
    patch({ lead: "" });
    // Put the caret back where it was, or the next Tab starts from the top
    // of the document.
    requestAnimationFrame(() => {
      const row = document.querySelector<HTMLElement>(`[data-lead="${target}"]`);
      row?.focus();
    });
  }

  if (error && !tree) {
    return (
      <section className="max-w-2xl">
        <h1 className="text-xl font-semibold tracking-tight">Leads</h1>
        <p role="alert" className="mt-4 text-alarm">
          {error}
        </p>
      </section>
    );
  }

  if (tree && tree.cities.length === 0) {
    return (
      <section className="max-w-2xl">
        <h1 className="text-xl font-semibold tracking-tight">Leads</h1>
        <p className="mt-2 text-dim">
          Nothing scraped yet. Start a run from{" "}
          <NavLink
            to="/generate"
            className="text-signal underline decoration-dotted underline-offset-4"
          >
            Generate
          </NavLink>{" "}
          and the cities will appear here.
        </p>
      </section>
    );
  }

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h1 className="text-xl font-semibold tracking-tight">Leads</h1>
        {tree && (
          <p className="font-mono text-[12px] text-faint">
            <span className="tabular text-dim">{tree.total}</span> scraped ·{" "}
            <span className="tabular text-signal">
              {tree.cities.reduce((n, c) => n + c.prospects, 0)}
            </span>{" "}
            worth pitching
          </p>
        )}
      </div>

      {tree && city && (
        <Tabs cities={shown} active={city.city} keep={filterQuery} />
      )}

      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 grow sm:max-w-xs">
          <label htmlFor="lead-search" className="eyebrow block">
            search
          </label>
          <input
            id="lead-search"
            type="search"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            placeholder="name, area or number"
            className="mt-1.5 h-11 w-full rounded-[4px] border border-line bg-raised
                       px-3 text-sm text-ink transition-colors duration-100
                       hover:border-faint placeholder:text-faint"
          />
        </div>

        {/* Only worth showing once there is more than one state to choose
            between — a dropdown with a single option is furniture. */}
        {tree && tree.states.length > 1 && (
          <div>
            <label htmlFor="lead-state" className="eyebrow block">
              state
            </label>
            <Select
              id="lead-state"
              value={state}
              onChange={(e) => patch({ state: e.target.value })}
              className="mt-1.5 w-auto"
            >
              <option value="">every state</option>
              {tree.states.map((s) => (
                <option key={s.state} value={s.state}>
                  {s.state} ({s.total})
                </option>
              ))}
            </Select>
          </div>
        )}

        <div>
          <label htmlFor="lead-web" className="eyebrow block">
            web
          </label>
          <Select
            id="lead-web"
            value={web}
            onChange={(e) => patch({ web: e.target.value })}
            className="mt-1.5 w-auto"
          >
            {WEB_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </Select>
        </div>

        <div>
          <label htmlFor="lead-call" className="eyebrow block">
            call
          </label>
          <Select
            id="lead-call"
            value={call}
            onChange={(e) => patch({ call: e.target.value })}
            className="mt-1.5 w-auto"
          >
            {CALL_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </Select>
        </div>

        <div>
          <label htmlFor="lead-status" className="eyebrow block">
            outreach
          </label>
          <Select
            id="lead-status"
            value={status}
            onChange={(e) => patch({ status: e.target.value })}
            className="mt-1.5 w-auto"
          >
            {STATUS_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </Select>
        </div>

        <div>
          <label htmlFor="lead-sort" className="eyebrow block">
            sort
          </label>
          <Select
            id="lead-sort"
            value={sort}
            onChange={(e) => patch({ sort: e.target.value })}
            className="mt-1.5 w-auto"
          >
            {SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
        </div>

        <Check
          id="lead-archived"
          label="show archived"
          hint="set aside for later"
          checked={archived}
          onChange={(next) => patch({ archived: next ? "1" : "" })}
        />

        {/* Full height, not `sm`: it sits in the filter row, and every tap
            target in that row is 44px. */}
        {filtered && (
          <Button
            variant="ghost"
            onClick={() =>
              patch({
                web: "",
                status: "",
                call: "",
                q: "",
                archived: "",
                state: "",
              })
            }
          >
            clear
          </Button>
        )}
      </div>

      {error && (
        <p role="alert" className="text-[13px] text-alarm">
          {error}
        </p>
      )}

      {/* A state whose cities have all been filtered out, or one tagged on a
          city with nothing scraped yet. Said plainly rather than rendering a
          page with no tabs and no table, which reads as a failure. */}
      {tree && state && shown.length === 0 && (
        <p className="text-[13px] text-dim">
          No leads scraped in {state} yet. Its cities are in{" "}
          <NavLink
            to="/generate"
            className="text-signal underline decoration-dotted underline-offset-4"
          >
            Generate
          </NavLink>
          , and the coverage table there says which are worth sweeping first.
        </p>
      )}

      {page && filtered && city && (
        <p aria-live="polite" className="font-mono text-[12px] text-faint">
          <span className="tabular text-dim">{page.total}</span> match in{" "}
          {city.city}
        </p>
      )}

      {sections.map((section) => {
        const open = !collapsed.has(section.name);
        const id = `section-${section.name.replace(/\W+/g, "-")}`;
        // A category with nothing left after filtering: say so, don't drop it.
        // Losing a section silently reads as data loss.
        const empty = section.leads.length === 0;

        return (
          <Card key={section.name}>
            <div className="flex flex-wrap items-center justify-between gap-x-3
                            border-b border-line pr-4">
              <h2>
                <button
                  type="button"
                  onClick={() => toggle(section.name)}
                  aria-expanded={open}
                  aria-controls={id}
                  className="flex min-h-11 items-center gap-2.5 px-4 text-left"
                >
                  <span
                    aria-hidden
                    className={cn(
                      "font-mono text-[11px] text-faint transition-transform",
                      "duration-100 motion-reduce:transition-none",
                      open ? "rotate-90" : "rotate-0",
                    )}
                  >
                    ▸
                  </span>
                  <span className="eyebrow text-ink">{section.name}</span>
                  <span className="font-mono text-[11px] tabular text-faint">
                    {count(section.leads.length, section.total)}
                  </span>
                </button>
              </h2>

              <p className="pl-4 font-mono text-[11px] tabular text-faint">
                <span className="text-signal">{section.prospects}</span>{" "}
                prospects · {section.contactable} with a number
              </p>
            </div>
            <div id={id} hidden={!open}>
              {empty ? (
                <p className="px-4 py-3 text-[13px] text-faint">
                  {loading
                    ? "reading…"
                    : filtered
                      ? "Nothing in this category matches the filters."
                      : "No leads."}
                </p>
              ) : (
                <LeadTable
                  leads={section.leads}
                  activeId={openId}
                  onToday={onToday}
                  onOpen={(lead) => patch({ lead: lead.place_id })}
                  onChanged={refresh}
                />
              )}
            </div>
          </Card>
        );
      })}

      {more && (
        <div className="flex items-center gap-3">
          <Button onClick={loadMore}>Load more</Button>
          <span className="font-mono text-[12px] tabular text-faint">
            {leads.length} of {page?.total} loaded
          </span>
        </div>
      )}

      {/* The drawer writes two things - a call and a pinned note - and both
          show in the row behind it. Without this the note you just typed
          appears in the panel and not on the line you typed it for, which
          reads as a save that did not take. */}
      <LeadDrawer
        placeId={openId}
        onClose={closeDrawer}
        onChanged={refresh}
      />
    </section>
  );
}
