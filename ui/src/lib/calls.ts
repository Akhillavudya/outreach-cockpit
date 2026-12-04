/**
 * How a call is spoken about, in one place — the phone's half of `leads.ts`.
 *
 * The colour logic follows the same rule as the rest of the app: brass means
 * "worth your attention", jade means confirmed, alarm means finished with. So
 * a callback is brass (it is a promise with a date on it and it is the thing
 * you must not forget), whatsapp-ok is jade (the call went the whole way),
 * not-picked is dim (it costs you nothing but a minute), and not-interested
 * is alarm — not because it is bad news, but because it is the one press that
 * changes what the rest of the app will do with the lead.
 */

import type { Tone } from "@/components/ui/badge";
import type { CallOutcome, CallState, Lead } from "@/lib/api";

/** The four, in the order the buttons are offered: the two that mean the call
 * went somewhere, then the two that end it. Matches `calls.ORDER` on the
 * server; `/api/calls/catalogue` is the authority and this is the fallback so
 * the table can render before that request lands. */
export const CALL_ORDER: CallOutcome[] = [
  "callback",
  "permission",
  "not_picked",
  "not_interested",
];

export const CALL_LABEL: Record<CallOutcome, string> = {
  callback: "callback",
  permission: "whatsapp ok",
  not_picked: "not picked",
  not_interested: "not interested",
};

/** Short enough for a dense row. The full label is the button's title. */
export const CALL_SHORT: Record<CallOutcome, string> = {
  callback: "callback",
  permission: "wa ok",
  not_picked: "no pick",
  not_interested: "not int.",
};

export const CALL_TONE: Record<CallOutcome, Tone> = {
  callback: "signal",
  permission: "jade",
  not_picked: "neutral",
  not_interested: "alarm",
};

/** The glyph beside each, so state is never carried by colour alone — the
 * same rule the queue rail follows with `✓ – ·`. */
export const CALL_GLYPH: Record<CallOutcome, string> = {
  callback: "↻",
  permission: "✓",
  not_picked: "·",
  not_interested: "✕",
};

/** Never null: a lead nobody has rung reads as zero dials, not as missing. */
export const NO_CALLS: CallState = {
  dials: 0,
  last: null,
  last_at: null,
  callback_at: null,
  note: null,
  crossed: false,
  interested: false,
};

export function callsOf(lead: Lead): CallState {
  return lead.calls ?? NO_CALLS;
}

/** True when the lead should be struck through wherever it is shown. */
export function isCrossed(lead: Lead): boolean {
  return callsOf(lead).crossed;
}

/**
 * A callback's date and how late it is — the same shape `dueLabel` gives a
 * follow-up, and for the same reason: a time rendered identically whether it
 * is at four this afternoon or was at four last Tuesday is how a promise you
 * made rots at the bottom of a list.
 *
 * The date part is compared, not the time. A 3pm callback you are looking at
 * at 4pm is due, not overdue by an hour — the time on it is what you said,
 * not a deadline.
 */
export function callbackLabel(iso: string | null): {
  text: string;
  due: boolean;
  late: number | null;
} {
  if (!iso) return { text: "—", due: false, late: null };
  const at = new Date(iso.length <= 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(at.getTime())) return { text: iso, due: false, late: null };

  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const on = new Date(at.getFullYear(), at.getMonth(), at.getDate());
  const days = Math.round((today.getTime() - on.getTime()) / 86_400_000);

  const timed = iso.length > 10;
  const date = at.toLocaleDateString([], { day: "2-digit", month: "short" });
  const clock = timed
    ? at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : "";

  let text: string;
  if (days === 0) text = timed ? `today ${clock}` : "today";
  else if (days === -1) text = timed ? `tomorrow ${clock}` : "tomorrow";
  else text = clock ? `${date} ${clock}` : date;

  return { text, due: days >= 0, late: days > 0 ? days : null };
}

/** What an `<input type="datetime-local">` wants for "an hour from now,
 * rounded" — the default the callback picker opens on, because the common
 * case is "ring them back later today". */
export function defaultCallback(): string {
  const at = new Date(Date.now() + 60 * 60 * 1000);
  at.setMinutes(at.getMinutes() >= 30 ? 30 : 0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}` +
    `T${pad(at.getHours())}:${pad(at.getMinutes())}`
  );
}
