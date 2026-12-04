import { useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { CallbacksDue } from "@/components/CallbacksDue";
import { DayBars } from "@/components/DayBars";
import { TallyStrip } from "@/components/TallyStrip";
import { TargetControl } from "@/components/TargetControl";
import { WeekBars } from "@/components/WeekBars";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import type { CityCalls, CityStats, PipelineRow, Run } from "@/lib/api";
import { elapsed, when } from "@/lib/format";
import { RUN_TONE, STATUS_LABEL, STATUS_TONE } from "@/lib/leads";
import { useMeta } from "@/lib/useMeta";
import { useStats, type Rebuild } from "@/lib/useStats";
import { cn } from "@/lib/utils";

const BAR: Record<Tone, string> = {
  neutral: "bg-faint/45",
  signal: "bg-signal",
  jade: "bg-jade",
  alarm: "bg-alarm",
};

/**
 * One number, and the sentence that says what it is.
 *
 * The number is set in mono and sized to be read across the room; the words
 * under it are the whole reason the tile is trustworthy, because a figure
 * without its definition is a figure you argue with.
 */
function Tile({
  label,
  value,
  suffix,
  tone = "ink",
  note,
  children,
}: {
  label: string;
  value: ReactNode;
  suffix?: ReactNode;
  tone?: "ink" | "signal" | "jade" | "alarm" | "faint";
  note: ReactNode;
  children?: ReactNode;
}) {
  return (
    <Card>
      <CardHead title={label} />
      <CardBody>
        <p className="flex items-baseline gap-1.5">
          <span
            className={cn(
              "font-mono text-[30px] leading-none tabular",
              tone === "ink" && "text-ink",
              tone === "signal" && "text-signal",
              tone === "jade" && "text-jade",
              tone === "alarm" && "text-alarm",
              tone === "faint" && "text-faint",
            )}
          >
            {value}
          </span>
          {suffix && (
            <span className="font-mono text-[15px] tabular text-faint">
              {suffix}
            </span>
          )}
        </p>
        <p className="mt-2 text-[12px] leading-snug text-dim">{note}</p>
        {children}
      </CardBody>
    </Card>
  );
}

/** The funnel. Every stage is listed even at zero — a status missing from the
 * list reads as a thing that can't happen. */
function Pipeline({ rows, total }: { rows: PipelineRow[]; total: number }) {
  return (
    <ul className="space-y-2">
      {rows.map((row) => {
        const tone = STATUS_TONE[row.status] ?? "neutral";
        const share = total ? (row.leads / total) * 100 : 0;
        return (
          <li
            key={row.status}
            className="grid grid-cols-[5.5rem_minmax(0,1fr)_3.5rem] items-center gap-3"
          >
            <span className="truncate text-[13px] text-dim">
              {STATUS_LABEL[row.status] ?? row.status}
            </span>
            <span className="h-2 w-full overflow-hidden rounded-[2px] bg-raised">
              <span
                className={cn("block h-full rounded-[2px]", BAR[tone])}
                style={{ width: row.leads ? `${Math.max(1.5, share)}%` : 0 }}
              />
            </span>
            <span className="text-right font-mono text-[12px] tabular text-ink">
              {row.leads}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * One city's dialling: what has been done there, and what is left.
 *
 * The section this sits in exists because "172 dials" is a number that says
 * the afternoons happened and nothing about where they happened. Guwahati at
 * 454 leads and Cherrapunji at 16 are not the same piece of work, and one
 * total hides which of them you have actually finished.
 *
 * Two kinds of number share the card, so the two rows are separated by a
 * rule and labelled apart. The top row counts **calls** — ringing one owner
 * three times is three dials, the same as everywhere else the word is used.
 * The bottom row counts **businesses**, which is why `left` is numbers you
 * have not tried rather than calls you have not made.
 *
 * `left` is a link, not a figure, because it is the only number here that is
 * also an instruction: it opens this city's uncalled leads, which is the
 * list you work down.
 */
function CallCityCard({ city }: { city: CityCalls }) {
  // Businesses rung, out of the ones with a number. The bar is the honest
  // version of "how far through this city am I" — the dial count is not,
  // because it climbs every time you re-ring the same shop.
  const share = city.callable ? (city.called / city.callable) * 100 : 0;
  const done = city.callable > 0 && city.left === 0;

  const dialled: [string, number, string, string][] = [
    ["dials", city.dials, "text-ink", "Calls placed here. Three tries at one owner is three."],
    ["interested", city.permission, city.permission ? "text-jade" : "text-faint",
      "Said yes to being sent something on WhatsApp."],
    ["callbacks", city.callback, city.callback ? "text-signal" : "text-faint",
      "Dials that ended in a promise to ring back."],
    ["no pick", city.not_picked, "text-faint",
      "Rang out, busy or switched off. Still a dial."],
  ];

  return (
    <Card className="flex flex-col">
      <CardHead
        title={city.city}
        aside={
          <span className="flex items-center gap-2.5">
            {city.today > 0 && (
              <span
                className="font-mono text-[11px] tabular text-signal"
                title="Dials here today — the outreach day, which rolls over at 5am"
              >
                +{city.today} today
              </span>
            )}
            <Link
              to={`/leads/${encodeURIComponent(city.city)}?call=uncalled`}
              className="font-mono text-[11px] text-faint underline decoration-dotted
                         underline-offset-4 hover:text-signal"
            >
              call
            </Link>
          </span>
        }
      />
      <CardBody className="flex flex-1 flex-col">
        <dl className="grid grid-cols-4 gap-2">
          {dialled.map(([label, n, ink, hint]) => (
            <div key={label} className="min-w-0" title={hint}>
              <dt className="truncate font-mono text-[10px] text-faint">{label}</dt>
              <dd className={cn("font-mono text-[17px] tabular", ink)}>{n}</dd>
            </div>
          ))}
        </dl>

        {/* The rule is doing real work: everything above it counts calls and
            everything below it counts businesses, and a card that ran the
            two together would invite you to subtract one from the other. */}
        <div className="mt-3 border-t border-line pt-3">
          <p className="flex items-baseline justify-between gap-3">
            <span className="font-mono text-[10px] text-faint">
              businesses rung
            </span>
            <span className="font-mono text-[11px] tabular text-dim">
              {city.called} / {city.callable}
            </span>
          </p>
          <span className="mt-1.5 block h-2 w-full overflow-hidden rounded-[2px]
                           bg-raised">
            <span
              className={cn("block h-full rounded-[2px]", done ? BAR.jade : BAR.signal)}
              style={{ width: city.called ? `${Math.max(1.5, share)}%` : 0 }}
            />
          </span>
          <p className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1
                        text-[12px] leading-snug text-dim">
            {done ? (
              <span className="text-jade">
                Every callable number here has been rung at least once.
              </span>
            ) : (
              <>
                <Link
                  to={`/leads/${encodeURIComponent(city.city)}?call=uncalled`}
                  className="font-mono tabular text-signal underline decoration-dotted
                             underline-offset-4 hover:text-ink"
                >
                  {city.left} left
                </Link>
                <span className="text-faint">
                  {city.leads - city.callable > 0
                    ? `${city.leads - city.callable} of ${city.leads} have no number or are closed`
                    : `all ${city.leads} have a number`}
                </span>
              </>
            )}
            {city.not_interested > 0 && (
              <span className="text-faint">
                {city.not_interested} said no
                {city.crossed !== city.not_interested
                  ? ` · ${city.crossed} crossed out`
                  : ""}
              </span>
            )}
          </p>
        </div>
      </CardBody>
    </Card>
  );
}

/** A city, its pool, and the button that writes its call sheet again. */
function CityCard({
  city,
  state,
  onRebuild,
}: {
  city: CityStats;
  state: Rebuild | undefined;
  onRebuild: () => void;
}) {
  const running = Boolean(state && !state.done);
  const run = state?.run;

  const figures: [string, number, string][] = [
    ["leads", city.leads, "text-ink"],
    ["prospects", city.prospects, "text-signal"],
    ["messaged", city.messaged, "text-ink"],
    ["replied", city.replied, "text-jade"],
  ];

  return (
    <Card className="flex flex-col">
      <CardHead
        title={city.city}
        aside={
          <Link
            to={`/leads/${encodeURIComponent(city.city)}`}
            className="font-mono text-[11px] text-faint underline decoration-dotted
                       underline-offset-4 hover:text-dim"
          >
            open
          </Link>
        }
      />
      <CardBody className="flex flex-1 flex-col">
        <dl className="grid grid-cols-4 gap-2">
          {figures.map(([label, n, ink]) => (
            <div key={label} className="min-w-0">
              <dt className="truncate font-mono text-[10px] text-faint">{label}</dt>
              <dd className={cn("font-mono text-[17px] tabular", ink)}>{n}</dd>
            </div>
          ))}
        </dl>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
          <Button size="sm" onClick={onRebuild} disabled={running}>
            {running ? "rebuilding…" : "rebuild workbook"}
          </Button>
          {state?.error && (
            <span className="min-w-0 flex-1 text-[12px] text-alarm
                             [overflow-wrap:anywhere]">
              {state.error}
            </span>
          )}
          {run && state?.done && !state.error && (
            <span
              className={cn(
                "font-mono text-[11px]",
                run.status === "done" ? "text-jade" : "text-alarm",
              )}
            >
              {run.status === "done"
                ? `written · ${run.on_list ?? "?"} on the call list`
                : `run #${run.id} ${run.status}`}
            </span>
          )}
        </div>
        <p className="mt-2 text-[11px] leading-snug text-faint">
          Writes the call sheet again from the database. Scrapes nothing, and
          keeps the columns you typed into.
        </p>
      </CardBody>
    </Card>
  );
}

function Runs({ runs }: { runs: Run[] }) {
  if (!runs.length) {
    return (
      <CardBody className="text-[13px] text-faint">
        Nothing has been run from here yet. Start one from{" "}
        <Link
          to="/generate"
          className="text-dim underline decoration-dotted underline-offset-4
                     hover:text-ink"
        >
          Generate
        </Link>
        .
      </CardBody>
    );
  }

  return (
    <ul>
      {runs.map((run) => (
        <li
          key={run.id}
          className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b
                     border-line px-4 py-2.5 last:border-b-0"
        >
          <span className="font-mono text-[12px] tabular text-faint">#{run.id}</span>
          <span className="min-w-0 flex-1 truncate text-[13px] text-ink">
            {run.city}
            <span className="text-faint">
              {" · "}
              {run.rebuild
                ? "workbook rebuild"
                : run.categories.includes("*")
                  ? "all categories"
                  : run.categories.join(", ") || "—"}
            </span>
          </span>
          <span className="font-mono text-[11px] tabular text-dim">
            {run.leads_new === null ? "—" : `+${run.leads_new}`}
          </span>
          <span className="font-mono text-[11px] tabular text-faint">
            {run.finished_at ? elapsed(run.started_at, run.finished_at) : "—"}
          </span>
          <span className="font-mono text-[11px] tabular text-faint">
            {when(run.started_at)}
          </span>
          <Badge tone={RUN_TONE[run.status]}>{run.status}</Badge>
        </li>
      ))}
    </ul>
  );
}

/**
 * Dashboard.
 *
 * The phone is the top of the page, because the phone is what gets worked
 * first: dials today, who said yes, who wants ringing back, who didn't pick
 * up. `dials` is the only figure here that counts an event rather than a
 * person — the thing it measures is whether the afternoon happened, and
 * ringing one owner three times really is three dials.
 *
 * WhatsApp keeps its own section further down, in the same words the Send
 * page and the queue builder use, because they come from the same functions.
 * Nothing on either half is a placeholder: every figure on this page is one
 * query away from `tests/test_stats.py`, which recomputes it a second way.
 */
export function Dashboard() {
  const { meta, reload: reloadMeta } = useMeta();
  const { stats, loading, error, reload, rebuilds, rebuild } = useStats();

  // The header carries the same target, and it can be changed from up there
  // while this page is open. Two panels showing different targets at once is
  // the bug that got noticed, so this page re-reads whenever the header's
  // copy moves. `first` skips the mount, where useStats has already fetched.
  const target = meta?.dials_today?.target;
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    void reload();
  }, [target, reload]);

  if (error) {
    return (
      <section className="max-w-2xl">
        <h1 className="text-xl font-semibold tracking-tight">Dashboard</h1>
        <Card className="mt-5 border-alarm/40">
          <CardBody>
            <p className="text-alarm [overflow-wrap:anywhere]">{error}</p>
            <p className="mt-2 text-[13px] text-dim">
              Start the backend, then reload:
            </p>
            <pre className="mt-2 overflow-x-auto rounded-[4px] border border-line
                            bg-base px-3 py-2.5">
              <code className="font-mono text-[12px]">
                uvicorn cockpit.app:app --reload
              </code>
            </pre>
          </CardBody>
        </Card>
      </section>
    );
  }

  if (loading || !stats) {
    return <p className="text-[13px] text-dim">Counting…</p>;
  }

  const { totals, week, cap, today, calls } = stats;
  const health = cap.health;
  const judged = health.sends >= health.min_sends;
  const over = judged && health.rate > health.threshold;
  const left = Math.max(0, cap.cap - today.sent);
  // Answered = the call reached a person who said something. Not picked is
  // most of a day's dialling and is the denominator, not a failure.
  const reached =
    calls.today.permission + calls.today.callback + calls.today.not_interested;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">
            Dashboard
          </h1>
          <p className="mt-0.5 text-[13px] text-dim">
            Everything the database can prove about the calling and the
            messaging so far.
          </p>
        </div>
        <p className="flex flex-wrap items-center gap-2">
          <Badge>
            <span className="tabular">{totals.leads}</span> leads
          </Badge>
          <Badge tone="signal">
            <span className="tabular">{totals.prospects}</span> worth pitching
          </Badge>
          <Badge tone={calls.pool.called ? "jade" : "neutral"}>
            <span className="tabular">{calls.pool.called}</span> rung
          </Badge>
          <Badge tone={calls.pool.crossed ? "alarm" : "neutral"}>
            <span className="tabular">{calls.pool.crossed}</span> crossed out
          </Badge>
        </p>
      </header>

      {/* The phone, today. Five tiles because the user asked for five
          numbers, and they are the five a cold-calling afternoon produces. */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Tile
          label="dials today"
          value={calls.today.dials}
          suffix={`of ${calls.target.target}`}
          tone={
            calls.target.hit ? "jade" : calls.today.dials ? "signal" : "faint"
          }
          note={
            calls.today.dials ? (
              <>
                Calls placed, not businesses — ringing one owner twice is two.{" "}
                {reached} reached a person.
              </>
            ) : (
              <>
                Nothing dialled yet today. Every press in the Leads table's{" "}
                <em>call</em> column counts here, “not picked” included.
              </>
            )
          }
        >
          {/* The target is a decision, so it is changed where the number it
              judges is read - here and in the header, the same control. */}
          <div className="mt-3 flex items-center justify-between gap-2 border-t border-line pt-2">
            <span className="font-mono text-[11px] text-faint">
              {calls.target.hit
                ? `target of ${calls.target.target} hit`
                : `${calls.target.left} to go`}
            </span>
            <TargetControl
              value={calls.target}
              onChanged={() => {
                void reload();
                // And the header, which counts towards the same number.
                reloadMeta();
              }}
              align="right"
            />
          </div>
        </Tile>

        <Tile
          label="interested"
          value={calls.today.permission}
          suffix={reached ? `of ${reached}` : undefined}
          tone={calls.today.permission ? "jade" : "faint"}
          note={
            <>
              Said yes to being sent something on WhatsApp today.{" "}
              {calls.week.permission} this week.
            </>
          }
        />

        <Tile
          label="callbacks"
          value={calls.callbacks.due}
          suffix={calls.callbacks.booked ? `of ${calls.callbacks.booked}` : undefined}
          tone={calls.callbacks.due ? "signal" : "faint"}
          note={
            calls.callbacks.booked ? (
              <>
                Promised and already due — the panel beside this lists them.{" "}
                {calls.today.callback} booked today
                {calls.callbacks.booked > calls.callbacks.due
                  ? `, ${calls.callbacks.booked - calls.callbacks.due} still to come`
                  : ""}
                .
              </>
            ) : (
              <>
                Nothing booked. Press ↻ after a call to promise one — a callback
                without a date is just a note saying they were busy.
              </>
            )
          }
        />

        <Tile
          label="not picked"
          value={calls.today.not_picked}
          tone="faint"
          note={
            <>
              Rang out, busy or switched off. Most of a day's dialling, and it
              counts as a dial — {calls.week.not_picked} this week.
            </>
          }
        />

        <Tile
          label="not interested"
          value={calls.today.not_interested}
          tone={calls.today.not_interested ? "alarm" : "faint"}
          note={
            <>
              Struck out today; {calls.pool.crossed} in all. Crossed through in
              the table and no longer offered for WhatsApp — nothing is deleted
              and no do-not-call row is written.
            </>
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          <CardHead
            title="two weeks on the phone"
            aside={
              <span className="font-mono text-[11px] tabular text-faint">
                {calls.total.dials} dials ever
              </span>
            }
          />
          <CardBody>
            <DayBars series={calls.daily} />
            <p className="mt-4 border-t border-line pt-3 text-[12px] text-faint">
              The four bands add up to the day's dials by construction, so the
              bar is the tally. {calls.pool.called} of {calls.pool.callable}{" "}
              callable businesses have been rung at least once —{" "}
              <Link
                to="/leads?call=uncalled"
                className="text-dim underline decoration-dotted underline-offset-4
                           hover:text-ink"
              >
                {calls.pool.left} left
              </Link>
              .
            </p>
          </CardBody>
        </Card>

        <CallbacksDue />
      </div>

      {/* Where the dialling went. The tiles above say whether the afternoon
          happened; this says which city it happened in, which is the only
          version of the question worth asking once three cities are open at
          once. Every column here sums to the tile above it — the per-city
          rows and `pool` come from the same two statements, and
          tests/test_stats.py checks that they still agree. */}
      {calls.cities.length > 0 && (
        <section className="space-y-3">
          <h2 className="eyebrow flex flex-wrap items-baseline gap-x-3">
            cold calls by city
            <span className="font-mono text-[11px] tracking-normal
                             normal-case tabular text-faint">
              {calls.total.dials} dials across {calls.pool.called} of{" "}
              {calls.pool.callable} callable businesses
            </span>
          </h2>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {calls.cities.map((city) => (
              <CallCityCard key={city.city} city={city} />
            ))}
          </div>
        </section>
      )}

      <h2 className="eyebrow pt-2">whatsapp</h2>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Tile
          label="sent today"
          value={today.sent}
          suffix={`/ ${cap.cap}`}
          tone={today.sent ? "signal" : "faint"}
          note={
            today.planned
              ? `${today.pending} still pending, ${today.skipped} skipped, ${left} left under the cap.`
              : "Today's list hasn't been built yet."
          }
        >
          <TallyStrip
            className="mt-3"
            sent={today.sent}
            skipped={today.skipped}
            cap={cap.cap}
          />
        </Tile>

        <Tile
          label="this week"
          value={week.positive}
          suffix={week.replied ? `of ${week.replied}` : undefined}
          tone={week.positive ? "jade" : "faint"}
          note={
            <>
              Businesses that replied positively since{" "}
              {new Date(`${week.start}T00:00:00`).toLocaleDateString([], {
                day: "numeric",
                month: "short",
              })}
              . Counted per business — three touches to one owner is one.
            </>
          }
        />

        <Tile
          label="send health"
          value={judged ? `${Math.round(health.rate * 100)}%` : "—"}
          tone={!judged ? "faint" : over ? "alarm" : "jade"}
          note={
            judged ? (
              <>
                {health.bad} of the last {health.sends} businesses blocked you or
                said no, within {health.days} days. Threshold{" "}
                {Math.round(health.threshold * 100)}%
                {health.held ? " — the ramp is frozen until it drops." : "."}
              </>
            ) : (
              <>
                Not enough sends to judge: {health.sends} of {health.min_sends}{" "}
                in the last {health.days} days. One wrong number out of three is
                33% and means nothing.
              </>
            )
          }
        />

        <Tile
          label="pool"
          value={totals.contactable}
          suffix={`/ ${totals.leads}`}
          note={
            <>
              Have a phone number and are open for business.{" "}
              {totals.messaged} messaged so far
              {totals.archived ? `, ${totals.archived} set aside` : ""}.
            </>
          }
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHead
            title="pipeline"
            aside={
              <span className="font-mono text-[11px] tabular text-faint">
                {totals.leads} leads
              </span>
            }
          />
          <CardBody>
            <Pipeline rows={stats.pipeline} total={totals.leads} />
            <p className="mt-4 border-t border-line pt-3 text-[12px] text-faint">
              Every lead is in exactly one of these, so the column adds up to{" "}
              {totals.leads}. A lead nobody has touched is <em>new</em>;{" "}
              <em>queued</em> means a queue picked it up on some day and nothing
              came of it yet.
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHead title="eight weeks" />
          <CardBody className="space-y-6">
            <WeekBars
              title="messages sent"
              unit="message"
              tone="signal"
              series={stats.weekly.map((w) => ({ week: w.week, value: w.sent }))}
            />
            <WeekBars
              title="businesses that replied"
              unit="business"
              tone="jade"
              series={stats.weekly.map((w) => ({
                week: w.week,
                value: w.replied,
              }))}
            />
          </CardBody>
        </Card>
      </div>

      <section className="space-y-3">
        <h2 className="eyebrow">cities</h2>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {stats.cities.map((city) => (
            <CityCard
              key={city.city}
              city={city}
              state={rebuilds[city.city]}
              onRebuild={() => void rebuild(city.city)}
            />
          ))}
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <Card className="overflow-hidden">
          <CardHead
            title="recent runs"
            aside={
              <Link
                to="/generate"
                className="font-mono text-[11px] text-faint underline
                           decoration-dotted underline-offset-4 hover:text-dim"
              >
                all runs
              </Link>
            }
          />
          <Runs runs={stats.runs} />
        </Card>

        <Card>
          <CardHead title="environment" />
          <CardBody className="space-y-2">
            <p className="flex items-center justify-between gap-3">
              <span className="text-[13px] text-dim">tables</span>
              <Badge tone={meta?.migrated ? "jade" : "alarm"}>
                {meta?.migrated ? "migrated" : "run migrate"}
              </Badge>
            </p>
            <p className="flex items-center justify-between gap-3">
              <span className="text-[13px] text-dim">gemini key</span>
              <Badge tone={meta?.gemini_key ? "jade" : "alarm"}>
                {meta?.gemini_key ? "set" : "missing"}
              </Badge>
            </p>
            <p className="flex items-center justify-between gap-3">
              <span className="text-[13px] text-dim">link scheme</span>
              <Badge>{meta?.link_scheme ?? "—"}</Badge>
            </p>
            <p className="flex items-center justify-between gap-3">
              <span className="text-[13px] text-dim">cap</span>
              <Badge tone={health.held ? "alarm" : "neutral"} title={
                `base ${cap.base} + ${cap.step} per week you send in, ceiling ${cap.ceiling}`
              }>
                {cap.cap} / day
              </Badge>
            </p>
            {/* "Weeks" is weeks you actually sent in, not weeks elapsed. The
                distinction matters: the calendar version handed you the
                ceiling after a month of doing nothing, which is exactly the
                pattern the ramp exists to prevent. */}
            <p className="pt-1 text-[11px] leading-snug text-faint">
              {health.held
                ? "Held at the base rate because the block and negative rate went over the threshold."
                : cap.rested
                  ? `Nothing sent for ${cap.idle_days} days, so the ramp started over — it resets after ${cap.gap_days}. Base ${cap.base}, +${cap.step} per week you work.`
                  : `${cap.weeks_worked} week${cap.weeks_worked === 1 ? "" : "s"} worked: base ${cap.base}, +${cap.step} for each one after the first, ceiling ${cap.ceiling}.`}
            </p>
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
