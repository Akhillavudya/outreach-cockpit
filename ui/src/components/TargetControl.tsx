import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, type DialTarget } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Round numbers you actually pick when you sit down to call. Not a slider:
 * an afternoon is 20 or 40 or 60 dials, never 37. */
const PRESETS = [20, 30, 40, 60, 100];

/** How wide the panel wants to be, and how close to the edge it may sit. */
const PANEL = 264;
const EDGE = 12;

/**
 * How many dials today is aiming at, and the panel that changes it.
 *
 * A target, not a cap — which is the whole distinction this control has to
 * carry. `daily_cap` on the Send page is a ceiling: the queue builder
 * computes it from the ramp and the health hold, it refuses to go past it,
 * and you cannot type it. This is the opposite. You choose it, nothing
 * enforces it, and beating it is a good afternoon rather than an error.
 *
 * Per day, because a Saturday afternoon and a Tuesday after work are not the
 * same afternoon. A day you never set one for uses the `dial_target` knob
 * from config.yaml, and "back to the default" deletes the row rather than
 * writing the number in — so changing the knob still moves every day that
 * never disagreed with it.
 */
export function TargetControl({
  value,
  onChanged,
  className,
  align = "left",
}: {
  value: DialTarget;
  /** Called with the new target after the write lands, so the caller can
   * re-read rather than guess. */
  onChanged: (next: DialTarget) => void;
  className?: string;
  /** Which edge of the trigger the panel hangs off. `right` for a control
   * sitting near the right edge of its container. */
  align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(String(value.target));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const fieldId = useId();
  const [at, setAt] = useState({ top: 0, left: 0, width: PANEL });

  // Measured and placed against the viewport rather than hung off the
  // trigger with `absolute`, for two reasons that are both real here. The
  // header has `backdrop-filter` on it, which makes it the containing block
  // for anything `fixed` inside it - so the panel is portalled to <body>.
  // And at 320px a 264px panel hanging off a trigger a third of the way
  // across the screen runs off the right edge, which is a page that scrolls
  // sideways. Clamped to the viewport, it cannot.
  const place = useCallback(() => {
    const rect = trigger.current?.getBoundingClientRect();
    if (!rect) return;
    const width = Math.min(PANEL, window.innerWidth - EDGE * 2);
    const wanted = align === "right" ? rect.right - width : rect.left;
    const left = Math.max(EDGE, Math.min(wanted, window.innerWidth - width - EDGE));
    setAt({ top: rect.bottom + 4, left, width });
  }, [align]);

  useLayoutEffect(() => {
    if (!open) return;
    place();
    // The header does not move, but the dashboard tile scrolls with the
    // page. Following is cheaper than the alternative, which is a panel
    // floating over the wrong number.
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  // Reopening on a day whose target moved elsewhere should show the target,
  // not whatever was half-typed last time.
  useEffect(() => {
    if (open) {
      setDraft(String(value.target));
      setError(null);
      field.current?.focus();
      field.current?.select();
    }
  }, [open, value.target]);

  // Escape closes, and so does a click anywhere else. A panel you can only
  // dismiss by pressing the same small button again is a panel you fight.
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const away = (e: MouseEvent) => {
      const node = e.target as Node;
      // The panel is portalled to <body>, so it is not inside `box` any
      // more - a click in it would otherwise close it.
      if (box.current?.contains(node) || panel.current?.contains(node)) return;
      setOpen(false);
    };
    document.addEventListener("keydown", key);
    document.addEventListener("mousedown", away);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("mousedown", away);
    };
  }, [open]);

  async function commit(next: number | "default") {
    setBusy(true);
    setError(null);
    try {
      const result =
        next === "default"
          ? await api.calls.clearTarget(value.day)
          : await api.calls.setTarget(next, value.day);
      onChanged(result);
      setOpen(false);
    } catch (e) {
      // A 400 here is a sentence about the number — "between 1 and 500" —
      // and is the only way to find out what the bounds are.
      setError(e instanceof ApiError ? e.message : "Couldn't set that.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div ref={box} className={cn("relative", className)}>
      <button
        ref={trigger}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="dialog"
        title={
          value.source === "set"
            ? `Aiming at ${value.target} dials today — you set this. Press to change it.`
            : `Aiming at ${value.target} dials today, from the dial_target ` +
              `setting. Press to choose a target for today.`
        }
        className={cn(
          "flex min-h-8 items-center gap-1.5 rounded-[3px] px-1.5",
          "font-mono text-[11px] text-dim underline decoration-dotted",
          "underline-offset-4 transition-colors duration-100 hover:text-ink",
          open && "text-ink",
        )}
      >
        <span aria-hidden>◎</span>
        target
      </button>

      {open && createPortal(
        <div
          ref={panel}
          role="dialog"
          aria-label="Choose today's dial target"
          style={{ top: at.top, left: at.left, width: at.width }}
          // Opaque, not `glass`. The rails and the header strip are glass
          // because what shows through them is a page you are still reading;
          // a panel you are typing a number into over a dashboard full of
          // other numbers has to win.
          className="fixed z-50 rounded-[5px] border border-line bg-base p-3
                     shadow-xl"
        >
          <p className="text-[12px] leading-snug text-dim">
            Dials to aim at on{" "}
            <span className="font-mono text-ink">{value.day}</span>. Nothing
            stops at it — it's what the strip counts towards.
          </p>

          <div className="mt-2.5 flex flex-wrap gap-1">
            {PRESETS.map((n) => (
              <button
                key={n}
                type="button"
                disabled={busy}
                onClick={() => void commit(n)}
                aria-pressed={n === value.target}
                className={cn(
                  "inline-flex min-h-11 min-w-11 items-center justify-center",
                  "rounded-[3px] border px-2 font-mono text-[12px] tabular",
                  "transition-colors duration-100",
                  "disabled:pointer-events-none disabled:opacity-40",
                  n === value.target
                    ? "border-signal bg-signal/15 text-signal"
                    : "border-line bg-raised text-dim hover:border-faint hover:text-ink",
                )}
              >
                {n}
              </button>
            ))}
          </div>

          <form
            className="mt-2 flex items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void commit(Number(draft));
            }}
          >
            <label htmlFor={fieldId} className="eyebrow shrink-0">
              or
            </label>
            <input
              ref={field}
              id={fieldId}
              type="number"
              inputMode="numeric"
              min={1}
              max={500}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              className="h-11 w-20 rounded-[4px] border border-line bg-raised px-2
                         font-mono text-[13px] tabular text-ink hover:border-faint"
            />
            <button
              type="submit"
              disabled={busy || !draft}
              className="inline-flex min-h-11 flex-1 items-center justify-center
                         rounded-[4px] border border-signal bg-signal px-3
                         font-mono text-[12px] text-signal-ink
                         disabled:pointer-events-none disabled:opacity-40"
            >
              set
            </button>
          </form>

          {/* Deletes the day's row rather than writing the default into it,
              so editing dial_target in config.yaml still moves this day. */}
          <p className="mt-2 flex items-center justify-between gap-2 text-[11px] text-faint">
            <span>
              {value.source === "set"
                ? `default is ${value.default}`
                : `from config.yaml`}
            </span>
            {value.source === "set" && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void commit("default")}
                className="flex min-h-8 items-center px-1 font-mono text-dim
                           underline decoration-dotted underline-offset-4
                           hover:text-ink disabled:pointer-events-none
                           disabled:opacity-40"
              >
                use the default
              </button>
            )}
          </p>

          {error && (
            <p role="alert" className="mt-2 text-[12px] text-alarm">
              {error}
            </p>
          )}
        </div>,
        document.body,
      )}
    </div>
  );
}
