import { useEffect, useRef } from "react";
import type { QueueItem } from "@/lib/api";
import { cn } from "@/lib/utils";

/** One glyph per state, in the same brass/jade vocabulary the tally strip and
 * the left rail already use. A colour alone would not survive being printed,
 * photographed, or looked at by someone who can't tell amber from green. */
const MARK: Record<QueueItem["state"], { glyph: string; className: string }> = {
  sent: { glyph: "✓", className: "text-jade" },
  skipped: { glyph: "–", className: "text-faint" },
  pending: { glyph: "·", className: "text-line" },
  // A day you planned and never worked, closed out by the next build. It
  // can't appear on today's rail — today's build is what writes it — but the
  // state is in the union and a missing key would render `undefined`.
  expired: { glyph: "×", className: "text-faint" },
};

/**
 * The day, as a ruled column.
 *
 * It exists so working the queue never feels like a slot machine — you can
 * see what is behind you, what is left, and that skipping something did not
 * make it vanish.
 */
export function QueueRail({
  items,
  current,
  onPick,
  onRemove,
  busy,
}: {
  items: QueueItem[];
  current: string | null;
  onPick: (placeId: string) => void;
  /** Take a pending item off today's list entirely. Different from skipping:
   * a skip is a statement about your afternoon and the lead comes back
   * tomorrow; this says it should not have been on the list at all. */
  onRemove?: (placeId: string) => void;
  busy?: boolean;
}) {
  const list = useRef<HTMLOListElement>(null);

  // Keep the card you're on in view when the keyboard moved you there.
  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>('[data-current="true"]');
    el?.scrollIntoView({ block: "nearest" });
  }, [current]);

  return (
    <ol
      ref={list}
      className="max-h-[calc(100dvh-14rem)] overflow-y-auto lg:max-h-[calc(100dvh-11rem)]"
    >
      {items.map((item) => {
        const active = item.lead.place_id === current;
        const mark = MARK[item.state];
        return (
          <li
            key={item.lead.place_id}
            className={cn(
              "flex items-center border-b border-line pr-1",
              active ? "bg-raised" : "hover:bg-raised/60",
            )}
          >
            <button
              type="button"
              data-current={active}
              aria-current={active ? "true" : undefined}
              onClick={() => onPick(item.lead.place_id)}
              className={cn(
                "flex min-h-11 min-w-0 flex-1 items-center gap-2.5 pl-3",
                "text-left text-[13px] transition-colors duration-100",
                active ? "text-ink" : "text-dim",
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "h-4 w-[2px] shrink-0 rounded-full",
                  active ? "bg-signal" : "bg-transparent",
                )}
              />
              <span className="w-6 shrink-0 font-mono text-[11px] tabular text-faint">
                {item.position}
              </span>
              <span
                className={cn("w-3 shrink-0 text-center font-mono", mark.className)}
              >
                {mark.glyph}
              </span>
              <span
                className={cn(
                  "min-w-0 flex-1 truncate",
                  item.state === "skipped" && "line-through decoration-faint",
                )}
              >
                {item.lead.name}
              </span>
              {item.reason === "followup" && (
                <span
                  title={
                    item.overdue_days
                      ? `Follow-up, message ${item.touch} — ${item.overdue_days} day${item.overdue_days === 1 ? "" : "s"} overdue`
                      : `Follow-up, message ${item.touch}`
                  }
                  className={cn(
                    "shrink-0 font-mono text-[10px]",
                    item.overdue_days ? "text-alarm" : "text-signal",
                  )}
                >
                  ↻{item.touch}
                  {/* The number of days late, not the date it was due. "10
                      Aug" read the same whether it was due tomorrow or four
                      days ago, which is how two wedged follow-ups sat at the
                      top of every morning's queue looking like a display
                      that had simply stopped updating. */}
                  {item.overdue_days ? `+${item.overdue_days}` : ""}
                </span>
              )}
              {item.reason === "manual" && (
                <span
                  title="You picked this one yourself"
                  className="shrink-0 font-mono text-[10px] text-faint"
                >
                  ✋
                </span>
              )}
              <span className="sr-only">
                {item.state === "sent"
                  ? "sent"
                  : item.state === "skipped"
                    ? "skipped today"
                    : "pending"}
                {item.reason === "manual" ? ", picked by hand" : ""}
                {item.overdue_days
                  ? `, ${item.overdue_days} day${item.overdue_days === 1 ? "" : "s"} overdue`
                  : ""}
              </span>
            </button>

            {/* Only on what hasn't gone out. A sent row is a record of a
                message that exists in someone's phone, and no button here
                gets to make it disappear. */}
            {onRemove && item.state !== "sent" && (
              <button
                type="button"
                disabled={busy}
                title={`Take ${item.lead.name} off today's list`}
                aria-label={`Remove ${item.lead.name} from today's list`}
                onClick={() => onRemove(item.lead.place_id)}
                className="flex size-11 shrink-0 items-center justify-center
                           font-mono text-[13px] text-faint transition-colors
                           duration-100 hover:text-alarm
                           disabled:pointer-events-none disabled:opacity-40"
              >
                ✕
              </button>
            )}
          </li>
        );
      })}
    </ol>
  );
}
