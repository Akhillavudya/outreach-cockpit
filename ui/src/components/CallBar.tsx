import { useEffect, useRef, useState } from "react";
import { api, ApiError, type CallOutcome, type Lead } from "@/lib/api";
import {
  CALL_GLYPH,
  CALL_LABEL,
  CALL_ORDER,
  CALL_SHORT,
  CALL_TONE,
  callbackLabel,
  callsOf,
  defaultCallback,
} from "@/lib/calls";
import { unworkable } from "@/lib/leads";
import { useMeta } from "@/lib/useMeta";
import { cn } from "@/lib/utils";

/**
 * The four buttons you press after a cold call, and the undo beside them.
 *
 * One press is one row in `calls` — never an edit. Ring the same business
 * twice in an afternoon and that is two dials, which is what the tally on the
 * dashboard is counting, and it is why a mis-click is fixed with `undo`
 * rather than by pressing a different button on top of it.
 *
 * `callback` is the one that stops to ask something: a callback with no date
 * is just a note saying they were busy, so pressing it opens a time field
 * defaulted to an hour from now, which is what "ring me back later" almost
 * always means.
 *
 * Rendered `dense` inside a table row and full-size in the drawer. Both are
 * 44px tall — this is the control that gets pressed forty times an evening,
 * often on a phone, sometimes while still holding one.
 */
export function CallBar({
  lead,
  dense = false,
  onChanged,
}: {
  lead: Lead;
  /** Table row: short labels, tight spacing, no note field. */
  dense?: boolean;
  /** Called after the write lands, so the caller can re-read from the server
   * rather than guess what the lead now looks like. */
  onChanged: () => void;
}) {
  const state = callsOf(lead);
  // The header counts today's dials against the day's target, and it is the
  // one number on screen that has to move the instant you press a button
  // here - a tally that only catches up on a page change is a tally you
  // stop believing.
  const { reload: reloadMeta } = useMeta();
  const [busy, setBusy] = useState<CallOutcome | "undo" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [booking, setBooking] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const dateBox = useRef<HTMLInputElement>(null);

  // The picker opens focused: it appeared because you pressed a button, and
  // the next thing you want is to type a time.
  useEffect(() => {
    if (booking !== null) dateBox.current?.focus();
  }, [booking]);

  const blocked = unworkable(lead);

  async function log(
    outcome: CallOutcome,
    opts: { callbackAt?: string | null } = {},
  ) {
    setBusy(outcome);
    setError(null);
    try {
      await api.calls.log(lead.place_id, outcome, {
        callbackAt: opts.callbackAt ?? null,
        note,
      });
      setBooking(null);
      setNote("");
      onChanged();
      reloadMeta();
    } catch (e) {
      // A 409 here is a sentence about what was wrong with the press —
      // a callback with no date, a date nobody can read — and is worth
      // reading rather than swallowing.
      setError(e instanceof ApiError ? e.message : "Couldn't log that.");
    } finally {
      setBusy(null);
    }
  }

  async function undo() {
    setBusy("undo");
    setError(null);
    try {
      await api.calls.undo(lead.place_id);
      onChanged();
      reloadMeta();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't undo that.");
    } finally {
      setBusy(null);
    }
  }

  function press(outcome: CallOutcome) {
    if (outcome === "callback") {
      setBooking((open) => (open === null ? defaultCallback() : null));
      return;
    }
    void log(outcome);
  }

  const due = callbackLabel(state.callback_at);

  return (
    <div
      className={cn("min-w-0", dense ? "space-y-1" : "space-y-3")}
      // The row underneath opens the drawer; pressing a button in here is
      // not "I want to read about this business", it is the whole action.
      onClick={(e) => e.stopPropagation()}
    >
      <div className={cn("flex flex-wrap items-center", dense ? "gap-1" : "gap-2")}>
        {CALL_ORDER.map((key) => {
          const on = state.last === key;
          const tone = CALL_TONE[key];
          const label = dense ? CALL_SHORT[key] : CALL_LABEL[key];
          return (
            <button
              key={key}
              type="button"
              disabled={busy !== null || Boolean(blocked)}
              aria-pressed={on}
              title={
                blocked
                  ? `This lead is ${blocked} — there is nothing to ring`
                  : `${CALL_LABEL[key]}${on ? " — the last call said this" : ""}`
              }
              onClick={() => press(key)}
              className={cn(
                "inline-flex min-h-11 items-center gap-1 rounded-[3px] border",
                "font-mono whitespace-nowrap transition-colors duration-100",
                "disabled:pointer-events-none disabled:opacity-40",
                dense ? "px-1.5 text-[11px]" : "px-2.5 text-[12px]",
                on && tone === "signal" && "border-signal bg-signal/15 text-signal",
                on && tone === "jade" && "border-jade bg-jade/15 text-jade",
                on && tone === "alarm" && "border-alarm bg-alarm/15 text-alarm",
                on && tone === "neutral" && "border-faint bg-raised text-ink",
                !on &&
                  "border-line bg-raised text-dim hover:border-faint hover:text-ink",
              )}
            >
              <span aria-hidden>{CALL_GLYPH[key]}</span>
              {label}
            </button>
          );
        })}

        {/* Only once there is something to take back. A permanently visible
            undo reads as a button you are expected to need. */}
        {state.dials > 0 && (
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void undo()}
            title={`Take back the last call — ${state.dials} logged against this lead`}
            className={cn(
              "flex min-h-11 items-center text-dim underline decoration-dotted",
              "underline-offset-4 hover:text-ink disabled:pointer-events-none",
              "disabled:opacity-40",
              dense ? "px-1 text-[11px]" : "px-1 text-[12px]",
            )}
          >
            undo
          </button>
        )}
      </div>

      {/* A callback is the one press that needs a second piece of
          information, so it is the one that stops to ask. */}
      {booking !== null && (
        <div
          className={cn(
            "flex flex-wrap items-center gap-2 rounded-[4px] border",
            "border-signal/40 bg-signal/5 p-2",
            // Wider than the table column it sits in, on purpose: a
            // datetime field squeezed into a flex row collapses to its
            // calendar icon, which is a date picker you cannot read a date
            // from. It overflows the cell for the few seconds it is open.
            dense && "w-max max-w-[22rem]",
          )}
        >
          <label
            htmlFor={`callback-${lead.place_id}`}
            className="eyebrow text-signal"
          >
            ring back
          </label>
          <input
            ref={dateBox}
            id={`callback-${lead.place_id}`}
            type="datetime-local"
            value={booking}
            onChange={(e) => setBooking(e.target.value)}
            className="h-11 min-w-[10.5rem] flex-1 rounded-[4px] border border-line
                       bg-raised px-2 font-mono text-[12px] text-ink"
          />
          <button
            type="button"
            disabled={busy !== null || !booking}
            onClick={() => void log("callback", { callbackAt: booking })}
            className="inline-flex min-h-11 items-center rounded-[4px] border
                       border-signal bg-signal px-3 font-mono text-[12px]
                       text-signal-ink disabled:pointer-events-none
                       disabled:opacity-40"
          >
            book it
          </button>
          <button
            type="button"
            onClick={() => setBooking(null)}
            className="flex min-h-11 items-center px-1 font-mono text-[12px]
                       text-dim underline decoration-dotted underline-offset-4
                       hover:text-ink"
          >
            cancel
          </button>
        </div>
      )}

      {/* The note rides along with the next press. Only in the drawer: a
          table row has no width for it, and typing one mid-scroll is not a
          thing anybody does. */}
      {!dense && booking === null && (
        <input
          type="text"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="note — goes on the next call you log"
          aria-label="Note for the next call logged against this lead"
          className="h-11 w-full rounded-[4px] border border-line bg-raised px-3
                     text-[13px] text-ink placeholder:text-faint
                     hover:border-faint"
        />
      )}

      {/* What the phone last said, in a sentence. Not a repeat of the button
          state above — this is the date and the note, which the buttons have
          no room for. */}
      {!dense && state.last && (
        <p className="text-[12px] leading-snug text-dim">
          <span className="font-mono text-faint">
            {state.dials} dial{state.dials === 1 ? "" : "s"}
          </span>
          {" · last: "}
          <span
            className={cn(
              CALL_TONE[state.last] === "alarm" && "text-alarm",
              CALL_TONE[state.last] === "jade" && "text-jade",
              CALL_TONE[state.last] === "signal" && "text-signal",
            )}
          >
            {CALL_LABEL[state.last]}
          </span>
          {state.callback_at && (
            <>
              {" · "}
              <span className={due.late ? "text-alarm" : "text-signal"}>
                {due.late
                  ? `was due ${due.text} — ${due.late}d ago`
                  : `due ${due.text}`}
              </span>
            </>
          )}
          {state.note && <> · “{state.note}”</>}
        </p>
      )}

      {error && (
        <p role="alert" className="text-[12px] text-alarm [overflow-wrap:anywhere]">
          {error}
        </p>
      )}
    </div>
  );
}
