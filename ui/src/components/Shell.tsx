import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { Boundary } from "@/components/Boundary";
import { TallyStrip } from "@/components/TallyStrip";
import { TargetControl } from "@/components/TargetControl";
import { ThemeToggle } from "@/components/ThemeToggle";
import { useMeta } from "@/lib/useMeta";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/generate", label: "Generate" },
  { to: "/leads", label: "Leads" },
  { to: "/send", label: "Send" },
  { to: "/replies", label: "Replies" },
];

function Rail() {
  const { meta } = useMeta();

  return (
    // On a narrow screen the five links are wider than the viewport, so the
    // rail scrolls inside itself. The page must never scroll sideways.
    <nav
      aria-label="Sections"
      className="glass flex shrink-0 gap-1 overflow-x-auto border-b border-line
                 px-3 py-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden
                 md:h-dvh md:w-52 md:flex-col md:gap-0.5 md:overflow-x-visible
                 md:border-r md:border-b-0 md:px-2.5 md:py-4"
    >
      {/* The one place violet appears as a fill. It marks the product, not a
          state, so it can be the loudest thing on the rail without competing
          with the brass that means "this lead is worth your time". */}
      <p className="hidden items-center gap-2.5 px-2 pb-5 md:flex">
        <span
          aria-hidden
          className="grid size-8 shrink-0 place-items-center rounded-[6px]
                     bg-linear-to-br from-accent to-signal font-mono text-[13px]
                     font-medium text-[var(--color-base)] shadow-signal"
        >
          C
        </span>
        <span className="min-w-0">
          <span className="block font-mono text-[13px] font-medium tracking-[0.14em] text-ink">
            COCKPIT
          </span>
          <span className="block font-mono text-[11px] text-faint">
            outreach
          </span>
        </span>
      </p>

      {NAV.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          className={({ isActive }) =>
            cn(
              "flex min-h-11 shrink-0 items-center rounded-[4px] px-3 text-[13px]",
              "transition duration-150 ease-out",
              isActive
                ? "bg-raised text-ink"
                : "text-dim hover:bg-raised/60 hover:text-ink",
            )
          }
        >
          {({ isActive }) => (
            <>
              {/* The active mark is a brass rule down the left edge - the same
                  pen that fills the tally. */}
              <span
                aria-hidden
                className={cn(
                  "mr-2.5 h-4 w-[2px] rounded-full",
                  isActive ? "bg-signal" : "bg-transparent",
                )}
              />
              {item.label}
            </>
          )}
        </NavLink>
      ))}

      <div className="hidden md:mt-auto md:block md:px-3">
        <dl className="space-y-1 border-t border-line pt-3 font-mono text-[11px]">
          <div className="flex justify-between">
            <dt className="text-faint">messageable</dt>
            <dd className="tabular text-dim">{meta?.messageable ?? "—"}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-faint">model</dt>
            <dd className="truncate pl-2 text-dim" title={meta?.model}>
              {meta?.model?.replace("gemini-", "") ?? "—"}
            </dd>
          </div>
        </dl>
      </div>
    </nav>
  );
}

function HeaderStrip() {
  const { meta, reload } = useMeta();
  // The phone, not WhatsApp. The strip used to count messages sent against
  // the daily cap, which is a number the send loop computes and enforces -
  // it belongs on the Send page, and it is still there. What you actually do
  // all day is dial, so that is what the header counts, against a target you
  // choose rather than a ceiling that is chosen for you.
  const dials = meta?.dials_today ?? null;

  // The same health the queue builder freezes the ramp on, not a second
  // opinion — /api/meta hands over `cap_detail` from `queue.cap_for`.
  //
  // Below the minimum it says so. A rate computed from three sends is one
  // wrong number away from 33%, and a green light that means nothing is worse
  // than no light: you'd learn to trust it.
  const health = meta?.cap_detail?.health ?? null;
  const judged = health !== null && health.sends >= health.min_sends;
  const over = judged && health.rate > health.threshold;
  const dot = !judged ? "bg-faint" : over ? "bg-alarm" : "bg-jade";
  const says = !judged
    ? health?.sends
      ? `${health.sends} of ${health.min_sends} sends — too few to judge`
      : "no sends yet"
    : over
      ? `${Math.round(health.rate * 100)}% blocked or refused`
      : "sending healthy";

  return (
    <header
      className="glass flex flex-wrap items-center justify-between gap-x-6 gap-y-2
                 border-b border-line px-5 py-1.5"
    >
      {/* The count and the tally are one fact, so they sit together and the
          tally reads as an annotation of the number rather than a widget. */}
      <div className="flex items-center gap-3">
        <p className="flex items-baseline gap-2.5">
          <span className="font-mono text-lg tabular text-ink">
            {dials?.dials ?? "—"}
            <span className={cn(dials?.hit ? "text-jade" : "text-faint")}>
              /{dials?.target ?? "—"}
            </span>
          </span>
          {/* Hitting it is marked in words as well as in colour, because
              every other state in this app is and this one is the one you
              actually want to see. */}
          <span className={cn("eyebrow", dials?.hit && "text-jade")}>
            dials today{dials?.hit ? " · target hit" : ""}
          </span>
        </p>
        {/* Before the strip, not after it. The strip is exactly as wide as
            the target is long, so a control sitting on its right jumps
            sideways the moment you change the number - away from the mouse
            that just pressed it. */}
        {dials && <TargetControl value={dials} onChanged={reload} />}
        {/* Hidden on a phone. Sixty ticks is three hundred pixels and a
            320px screen has none spare; the count to the left says the same
            thing in four characters. */}
        <TallyStrip
          className="hidden sm:flex"
          sent={dials?.dials ?? 0}
          skipped={0}
          cap={dials?.target ?? 0}
          label={
            dials
              ? dials.hit
                ? `${dials.dials} dials today, target of ${dials.target} hit.`
                : `${dials.dials} dials today, ${dials.left} short of ${dials.target}.`
              : "No call ledger yet."
          }
        />
      </div>

      <p className="flex items-center gap-3 font-mono text-[11px] text-dim">
        {/* Two cockpits pointed at two databases look identical. This is the
            only thing on screen that tells them apart, so it is loud. */}
        {meta?.sandbox && (
          <span
            title={meta.db}
            className="rounded-[3px] border border-alarm/50 bg-alarm/15 px-1.5
                       py-0.5 font-medium tracking-wide text-alarm"
          >
            SANDBOX DB
          </span>
        )}
        {/* The dot is an annotation on the words, never the message itself -
            state is not colour-only anywhere in this app. */}
        <Link
          to="/"
          title={
            health
              ? `${health.bad} of the last ${health.sends} businesses blocked ` +
                `you or said no. Threshold ${Math.round(health.threshold * 100)}%.`
              : undefined
          }
          className={cn(
            "flex min-h-8 items-center gap-2 rounded-[3px] px-1",
            "hover:text-ink",
            over && "text-alarm",
          )}
        >
          <span aria-hidden className={cn("h-2 w-2 rounded-full", dot)} />
          {says}
        </Link>
        <ThemeToggle />
      </p>
    </header>
  );
}

export function Shell() {
  // Keyed on the path so a page that failed to render gets a fresh boundary
  // when you navigate away, rather than staying broken for the session.
  const { pathname } = useLocation();

  return (
    <div className="md:flex">
      <Rail />
      <div className="flex min-w-0 flex-1 flex-col md:h-dvh">
        <HeaderStrip />
        {/* `min-h-0` is doing real work: a flex item's default min-height is
            `auto`, so without it a tall page pushes this column past h-dvh
            and the window scrolls instead of the main area. */}
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto px-5 py-6">
          <Boundary key={pathname}>
            <Outlet />
          </Boundary>
        </main>
      </div>
    </div>
  );
}
