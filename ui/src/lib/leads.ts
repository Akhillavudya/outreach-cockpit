/**
 * How a lead's state is spoken about, in one place.
 *
 * The colour logic is inverted from the usual, on purpose. This tool exists
 * to find businesses whose web presence is weak, so a weak grade is the good
 * news: brass means "worth your attention". A real website is dim, because
 * there is nothing here to sell.
 */

import type { Tone } from "@/components/ui/badge";
import type { Lead, OutreachStatus, Run } from "@/lib/api";

/** How a run's status is coloured. One map, because it was three — and when
 * `queued` was added to the union, three separate places had to be found. */
export const RUN_TONE: Record<Run["status"], Tone> = {
  queued: "neutral",
  running: "signal",
  done: "jade",
  failed: "alarm",
  cancelled: "neutral",
};

/** Long grades don't fit a dense row. The tooltip keeps the full one. */
const WEB_LABEL: Record<string, string> = {
  "None": "no site",
  "Social Only": "social only",
  "Free Builder": "free builder",
  "Dead Site": "dead site",
  "Real Site": "real site",
};

export function webLabel(status: string | null): string {
  if (!status) return "ungraded";
  return WEB_LABEL[status] ?? status.toLowerCase();
}

export function webTone(lead: Lead): Tone {
  if (!lead.web_status) return "neutral";
  return lead.is_prospect ? "signal" : "neutral";
}

export const STATUS_TONE: Record<OutreachStatus, Tone> = {
  new: "neutral",
  queued: "signal",
  sent: "jade",
  // A reply is the one thing on this page that wants you to do something.
  replied: "signal",
  won: "jade",
  cold: "neutral",
  dnc: "alarm",
};

export const STATUS_LABEL: Record<OutreachStatus, string> = {
  new: "new",
  queued: "queued",
  sent: "sent",
  replied: "replied",
  won: "won",
  cold: "cold",
  dnc: "do not call",
};

export function statusOf(lead: Lead): OutreachStatus {
  return lead.outreach?.status ?? "new";
}

/** `4.8★ 378`, or as much of it as the scrape actually found. */
export function ratingOf(lead: Lead): string {
  const rating = lead.rating ? lead.rating.toFixed(1) : null;
  const reviews = lead.reviews ?? null;
  if (rating && reviews !== null) return `${rating}★ ${reviews}`;
  if (rating) return `${rating}★`;
  if (reviews !== null) return `${reviews}`;
  return "—";
}

/** Why this lead can't be messaged, or null if it can. */
export function unworkable(lead: Lead): string | null {
  if (lead.closed) return "closed";
  if (!lead.phone_digits) return "no phone";
  return null;
}

/** A YYYY-MM-DD date as the tables show it: `01 Aug`, or the year too if it
 * isn't this one. Dates from SQLite have no time part, so `when()` from
 * format.ts - which is built for timestamps - would read oddly here. */
export function day(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  const opts: Intl.DateTimeFormatOptions =
    d.getFullYear() === new Date().getFullYear()
      ? { day: "2-digit", month: "short" }
      : { day: "2-digit", month: "short", year: "numeric" };
  return d.toLocaleDateString([], opts);
}

/**
 * How many days past due a date is, or null if it isn't past due.
 *
 * The browser half of `queue.overdue_days`. Both exist because the server
 * computes it for anything it already knows is a queue item, and the Leads
 * table shows a next-follow-up date for leads that are on no list at all.
 * Same definition, deliberately: a date rendered identically whether it was
 * due tomorrow or four days ago is what let two follow-ups sit wedged at the
 * top of every morning's queue looking like a display that had stopped
 * updating rather than a lead that needed a decision.
 */
export function overdueDays(iso: string | null): number | null {
  if (!iso) return null;
  const due = new Date(`${iso.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(due.getTime())) return null;
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const late = Math.round((today.getTime() - due.getTime()) / 86_400_000);
  return late > 0 ? late : null;
}

/** The follow-up date as the tables show it: the date, and how late it is. */
export function dueLabel(iso: string | null): { text: string; late: number | null } {
  const late = overdueDays(iso);
  return { text: day(iso), late };
}
