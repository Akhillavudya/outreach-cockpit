import { cn } from "@/lib/utils";

/**
 * A fortnight of dialling, one bar per day, stacked by what came of the call.
 *
 * Days rather than weeks, because calling is a daily habit and the question
 * it answers is "did I sit down and dial yesterday" — a weekly bucket cannot
 * tell you that, and it is the only question this chart is for.
 *
 * Stacked rather than four charts, which is the opposite of the choice
 * `WeekBars` makes, and for a real reason: sends and replies differ by an
 * order of magnitude and drawing them together would flatten one of them,
 * whereas the four dispositions are parts of one number — they add up to the
 * dial count by construction. A stack is the shape of that fact.
 *
 * Nothing is carried by colour alone: every bar is labelled with its own
 * total, and the whole chart is also an accessible sentence.
 */

export type DayPoint = {
  day: string;
  dials: number;
  callback: number;
  permission: number;
  not_picked: number;
  not_interested: number;
};

/** Bottom of the stack first: the ones the call reached a person on sit at
 * the base, so the good news is on the axis and does not float. */
const BANDS = [
  { key: "permission", label: "whatsapp ok", bar: "bg-jade", ink: "text-jade" },
  { key: "callback", label: "callback", bar: "bg-signal", ink: "text-signal" },
  { key: "not_interested", label: "not interested", bar: "bg-alarm/70", ink: "text-alarm" },
  { key: "not_picked", label: "not picked", bar: "bg-faint/45", ink: "text-dim" },
] as const;

function parts(iso: string): { day: string; full: string } {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return { day: iso, full: iso };
  return {
    day: String(d.getDate()),
    full: d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }),
  };
}

export function DayBars({
  series,
  className,
}: {
  series: DayPoint[];
  className?: string;
}) {
  const peak = Math.max(...series.map((p) => p.dials), 1);
  const total = series.reduce((n, p) => n + p.dials, 0);
  const worked = series.filter((p) => p.dials > 0).length;
  const first = series[0] ? parts(series[0].day).full : "";
  const last = series.length ? parts(series[series.length - 1].day).full : "";

  return (
    <figure className={cn("min-w-0", className)}>
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="eyebrow">dials per day</span>
        <span className="font-mono text-[11px] tabular text-faint">
          {total} across {worked} day{worked === 1 ? "" : "s"}
        </span>
      </figcaption>

      <div
        className="mt-3 flex items-end gap-[3px]"
        role="img"
        aria-label={
          `Dials per day from ${first} to ${last}: ` +
          series.map((p) => `${parts(p.day).full} ${p.dials}`).join(", ")
        }
      >
        {series.map((point, i) => {
          const { day, full } = parts(point.day);
          const now = i === series.length - 1;
          return (
            <div
              key={point.day}
              className="flex min-w-0 flex-1 flex-col items-center gap-1"
              title={
                point.dials
                  ? `${full}: ${point.dials} dial${point.dials === 1 ? "" : "s"} — ` +
                    BANDS.filter((b) => point[b.key])
                      .map((b) => `${point[b.key]} ${b.label}`)
                      .join(", ")
                  : `${full}: nothing dialled`
              }
            >
              <span
                className={cn(
                  "h-4 font-mono text-[10px] leading-4 tabular",
                  point.dials ? "text-ink" : "text-transparent",
                )}
              >
                {point.dials || "0"}
              </span>

              <div className="flex h-20 w-full flex-col-reverse items-center justify-start">
                {point.dials ? (
                  BANDS.map((band) => {
                    const n = point[band.key];
                    if (!n) return null;
                    return (
                      <div
                        key={band.key}
                        style={{ height: `${(n / peak) * 100}%` }}
                        className={cn(
                          "w-full max-w-[24px] first:rounded-t-[3px]",
                          band.bar,
                        )}
                      />
                    );
                  })
                ) : (
                  // A day nobody dialled is a rule on the baseline, not a
                  // gap — a missing bar reads as missing data.
                  <div className="h-[2px] w-full max-w-[24px] rounded-[1px] bg-line" />
                )}
              </div>

              <span
                className={cn(
                  "font-mono text-[10px] tabular",
                  now ? "text-dim" : "text-faint",
                )}
              >
                {day}
              </span>
            </div>
          );
        })}
      </div>

      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
        {BANDS.map((band) => (
          <li
            key={band.key}
            className="flex items-center gap-1.5 font-mono text-[11px] text-faint"
          >
            <span
              aria-hidden
              className={cn("h-2 w-2 rounded-[1px]", band.bar)}
            />
            <span className={band.ink}>{band.label}</span>
            <span className="tabular">
              {series.reduce((n, p) => n + p[band.key], 0)}
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
