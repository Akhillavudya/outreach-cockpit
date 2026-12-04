import { cn } from "@/lib/utils";

/** Past this many, one tick per unit stops fitting on a screen and stops
 * being countable by eye anyway. 60 is the ramp ceiling, so nothing the send
 * loop can produce ever crosses it - only a dial target you typed. */
const TICK_LIMIT = 60;

/**
 * The day's cap, drawn the way you'd actually count calls on paper: one tick
 * per lead, grouped in fives.
 *
 * A progress bar would say "48%". This says 12 sent, 2 skipped, 11 left, in
 * the same width - and the grouping means you can read it without counting.
 *
 * Above `TICK_LIMIT` it gives that up and draws a bar, because 120 ticks is
 * 500 pixels of something nobody counts. The words in `aria-label` are the
 * same either way, so the fallback loses the drawing and not the fact.
 */
export function TallyStrip({
  sent,
  skipped,
  cap,
  className,
  label: given,
}: {
  sent: number;
  skipped: number;
  cap: number;
  className?: string;
  /** Overrides the sentence read out to a screen reader. The strip counts
   * dials against a target in the header and messages against the cap on the
   * Send page; the ticks are the same drawing, the words are not. */
  label?: string;
}) {
  const total = Math.max(cap, sent + skipped);
  const marks = Array.from({ length: total }, (_, i) =>
    i < sent ? "sent" : i < sent + skipped ? "skipped" : "left",
  );

  const label =
    given ??
    (sent + skipped === 0
      ? `Nothing sent yet today. Cap ${cap}.`
      : `${sent} sent${skipped ? `, ${skipped} skipped` : ""}, ${
          total - sent - skipped
        } left of ${cap} today.`);

  if (total > TICK_LIMIT) {
    const done = total ? ((sent + skipped) / total) * 100 : 0;
    return (
      <div
        className={cn("h-2 w-24 overflow-hidden rounded-[2px] bg-line", className)}
        role="img"
        aria-label={label}
        title={label}
      >
        <span
          className="block h-full bg-signal transition-[width] duration-150"
          style={{ width: `${Math.min(100, done)}%` }}
        />
      </div>
    );
  }

  return (
    <div
      className={cn("flex items-end gap-[5px]", className)}
      role="img"
      aria-label={label}
      title={label}
    >
      {Array.from({ length: Math.ceil(total / 5) }, (_, group) => (
        <span key={group} className="flex items-end gap-[2px]">
          {marks.slice(group * 5, group * 5 + 5).map((state, i) => (
            <span
              key={i}
              className={cn(
                "h-3.5 w-[3px] rounded-[1px] transition-colors duration-150",
                state === "sent" && "bg-signal",
                state === "skipped" && "bg-faint/50",
                state === "left" && "bg-line",
              )}
            />
          ))}
        </span>
      ))}
    </div>
  );
}
