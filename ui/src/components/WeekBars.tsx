import { cn } from "@/lib/utils";

/**
 * Eight weeks of one measure, as a bar per week.
 *
 * Deliberately one series per chart. Messages sent and businesses that
 * replied differ by an order of magnitude, and drawing them against two
 * y-scales in one frame would make three replies look like a good week
 * against thirty sends. Two charts, one scale each, stacked — the weeks line
 * up, so you read them together without either lying about the other.
 *
 * Every bar is labelled with its own number, so nothing here is carried by
 * colour or by height alone: the chart is a shape you can skim and a row of
 * figures you can read.
 */

type Point = { week: string; value: number };

const TONES = {
  signal: { bar: "bg-signal", ink: "text-signal" },
  jade: { bar: "bg-jade", ink: "text-jade" },
} as const;

/** `10 Aug`, and just `10` under the bar where eight of them share 320px. */
function parts(iso: string): { day: string; full: string } {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return { day: iso, full: iso };
  return {
    day: String(d.getDate()),
    full: d.toLocaleDateString([], { day: "numeric", month: "short" }),
  };
}

export function WeekBars({
  title,
  series,
  tone = "signal",
  unit,
  className,
}: {
  title: string;
  series: Point[];
  tone?: keyof typeof TONES;
  /** What one counts, singular — "message", "business". */
  unit: string;
  className?: string;
}) {
  const peak = Math.max(...series.map((p) => p.value), 1);
  const total = series.reduce((n, p) => n + p.value, 0);
  const first = series[0] ? parts(series[0].week).full : "";
  const last = series.length ? parts(series[series.length - 1].week).full : "";

  return (
    <figure className={cn("min-w-0", className)}>
      <figcaption className="flex items-baseline justify-between gap-3">
        <span className="eyebrow">{title}</span>
        <span className="font-mono text-[11px] tabular text-faint">
          {total} in 8 weeks
        </span>
      </figcaption>

      <div
        className="mt-3 flex items-end gap-[3px]"
        role="img"
        aria-label={
          `${title}, week by week from ${first} to ${last}: ` +
          series
            .map((p) => `${parts(p.week).full} ${p.value}`)
            .join(", ")
        }
      >
        {series.map((point, i) => {
          const { day, full } = parts(point.week);
          const now = i === series.length - 1;
          const height = point.value
            ? `${Math.max(6, (point.value / peak) * 100)}%`
            : undefined;

          return (
            <div
              key={point.week}
              className="flex min-w-0 flex-1 flex-col items-center gap-1"
              title={`${full}: ${point.value} ${unit}${point.value === 1 ? "" : "s"}`}
            >
              <span
                className={cn(
                  "h-4 font-mono text-[10px] leading-4 tabular",
                  point.value ? TONES[tone].ink : "text-transparent",
                )}
              >
                {point.value || "0"}
              </span>

              <div className="flex h-16 w-full items-end justify-center">
                {height ? (
                  <div
                    style={{ height }}
                    className={cn(
                      "w-full max-w-[22px] rounded-t-[3px]",
                      TONES[tone].bar,
                    )}
                  />
                ) : (
                  // A zero week is a flat rule on the baseline, not a gap —
                  // a missing bar reads as missing data.
                  <div className="h-[2px] w-full max-w-[22px] rounded-[1px] bg-line" />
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

      <p className="mt-1.5 flex items-baseline justify-between gap-3 font-mono
                    text-[10px] text-faint">
        <span>{first}</span>
        <span>week starting · {last} is this week</span>
      </p>
    </figure>
  );
}
