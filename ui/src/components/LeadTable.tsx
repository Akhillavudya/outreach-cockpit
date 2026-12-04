import { useState } from "react";
import { CallBar } from "@/components/CallBar";
import { Badge } from "@/components/ui/badge";
import { api, ApiError, type Lead } from "@/lib/api";
import { CALL_LABEL, callbackLabel, callsOf } from "@/lib/calls";
import {
  dueLabel,
  ratingOf,
  statusOf,
  STATUS_LABEL,
  STATUS_TONE,
  unworkable,
  webLabel,
  webTone,
} from "@/lib/leads";
import { cn } from "@/lib/utils";

const COLUMNS = [
  { key: "business", label: "business" },
  { key: "area", label: "area" },
  { key: "web", label: "web" },
  { key: "score", label: "rating", align: "right" },
  { key: "phone", label: "phone" },
  // The widest column on the page, and deliberately so: this is the one you
  // press after every call, and it is what the table is for now.
  { key: "call", label: "call" },
  { key: "status", label: "outreach" },
  { key: "next", label: "next" },
  { key: "manage", label: "" },
] as const;

/**
 * A category's leads, one per line.
 *
 * The whole row is a click target, but the name is a real button, so the
 * table is worked the same way with a mouse or with tab and enter. Opening
 * one is a URL change and a GET; the call bar, the outreach cell and the two
 * buttons at the end are the exception - they write, each through the one
 * module allowed to write that thing.
 *
 * This is the sheet you work down while the phone is in your hand, so the
 * call bar is in the row rather than behind a click: forty numbers an evening
 * is forty presses, and every one of them opening a panel first would be a
 * different tool. The lead's own links moved into the name cell to pay for
 * the width.
 *
 * A note you pinned to a lead is shown under its name in brass, clamped to
 * two lines, because the whole reason you wrote "ring after 4pm" there was to
 * read it before dialling - one that lived only behind a click is one you
 * dial straight past. The drawer holds the full text and the edit box.
 *
 * A lead whose last call said "not interested" is struck through and dimmed -
 * still there, still readable, still openable, and no longer offered for
 * WhatsApp. Crossing out is not deleting: `delete` is the button at the end
 * of the row and it asks first, because it writes donotcall.csv.
 */
export function LeadTable({
  leads,
  activeId,
  onToday,
  onOpen,
  onChanged,
}: {
  leads: Lead[];
  activeId: string | null;
  /** place_ids already on today's queue, so a lead that is on it says so
   * instead of offering to put it there twice. */
  onToday: Set<string>;
  onOpen: (lead: Lead) => void;
  /** Called after a queue, archive or delete lands, so the caller can re-read
   * the list from the server rather than guess what it now looks like. */
  onChanged: () => void;
}) {
  // The place_id currently mid-request, so a second click on the same row
  // can't fire a second write while the first is still in flight.
  const [pending, setPending] = useState<string | null>(null);

  async function queue(lead: Lead) {
    setPending(lead.place_id);
    try {
      await api.queue.add(lead.place_id);
      onChanged();
    } catch (e) {
      // A 409 here is a sentence about why this business must not be
      // messaged, which is worth reading rather than swallowing.
      window.alert(e instanceof ApiError ? e.message : "Couldn't do that.");
    } finally {
      setPending(null);
    }
  }

  async function toggleArchive(lead: Lead) {
    setPending(lead.place_id);
    try {
      await api.leads.archive(lead.place_id, !lead.outreach?.archived);
      onChanged();
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : "Couldn't do that.");
    } finally {
      setPending(null);
    }
  }

  async function deleteLead(lead: Lead) {
    if (
      !window.confirm(
        `Delete ${lead.name}? This marks it do-not-call and adds it to ` +
          `donotcall.csv, so no future scrape pitches it again.`,
      )
    ) {
      return;
    }
    setPending(lead.place_id);
    try {
      await api.leads.remove(lead.place_id);
      onChanged();
    } catch (e) {
      window.alert(e instanceof ApiError ? e.message : "Couldn't do that.");
    } finally {
      setPending(null);
    }
  }

  return (
    // Nine columns, one of them a row of buttons, don't fit a phone. The
    // table scrolls inside this box; the page itself never scrolls sideways.
    <div className="overflow-x-auto">
      <table className="w-full min-w-[76rem] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-line text-left">
            {COLUMNS.map((c) => (
              <th
                key={c.key}
                scope="col"
                className={cn(
                  "px-3 py-2 font-mono text-[11px] font-medium tracking-[0.09em]",
                  "text-faint uppercase",
                  "align" in c && c.align === "right" && "text-right",
                )}
              >
                {c.label || <span className="sr-only">manage</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {leads.map((lead) => {
            const status = statusOf(lead);
            const blocked = unworkable(lead);
            const active = activeId === lead.place_id;
            const calls = callsOf(lead);
            // Struck through, not hidden. "Cross it out" is the whole
            // request: the row stays where it was so you can see you have
            // been through this stretch of the list.
            const crossed = calls.crossed;
            // The rule goes on the facts about the business - its name, where
            // it is, what its site is like - and never on the call bar or the
            // manage links. `line-through` propagates to inline descendants
            // and a child cannot cancel it, so putting it on the <tr> struck
            // through the very buttons you press to take it back.
            const strike = crossed
              ? "line-through decoration-alarm/70 decoration-1"
              : "";
            // Only these two can be queued. Everything past them is a lead
            // in a sequence, or one closed out, and the Send page owns what
            // happens to those next.
            const queueable = status === "new" || status === "queued";
            const listed = onToday.has(lead.place_id);

            return (
              <tr
                key={lead.place_id}
                onClick={() => onOpen(lead)}
                className={cn(
                  "cursor-pointer border-b border-line/60 last:border-0",
                  "transition-colors duration-100 hover:bg-raised/50",
                  active && "bg-raised",
                  crossed && "text-faint",
                )}
              >
                {/* A row header, not a plain cell: the business name is what
                    every other cell in the line is about. */}
                <th scope="row" className="max-w-[24rem] px-3 py-1.5 font-normal">
                  <span className="flex items-center gap-2">
                    <button
                      type="button"
                      data-lead={lead.place_id}
                      aria-current={active ? "true" : undefined}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpen(lead);
                      }}
                      className={cn(
                        "flex min-h-11 min-w-0 items-center gap-2 text-left",
                        active ? "text-signal" : "text-ink hover:text-signal",
                      )}
                    >
                      {/* The brass rule marks the open row, the same mark the
                          rail uses for the open page. */}
                      <span
                        aria-hidden
                        className={cn(
                          "h-4 w-[2px] shrink-0 rounded-full",
                          active ? "bg-signal" : "bg-transparent",
                        )}
                      />
                      <span className={cn("truncate", strike)}>{lead.name}</span>
                    </button>
                    {/* Ranked last by every sort here, so it earns a mark. */}
                    {lead.chain === "Yes" && (
                      <Badge title="Part of a chain — the decision isn't local">
                        chain
                      </Badge>
                    )}
                    {/* The strike-through is the signal; this is the word for
                        it, for anyone who can't see a line. */}
                    {crossed && (
                      <Badge tone="alarm" title="The last call said not interested">
                        crossed out
                      </Badge>
                    )}
                  </span>

                  {/* The pinned note, on the line under the name.
                      Brass, because it is by definition the thing about this
                      row worth your attention — you wrote it there so that
                      you would read it before dialling, and a note you have
                      to open a panel to find is one you dial straight past.
                      One line here; the drawer has the whole thing. */}
                  {lead.note && (
                    <span
                      className="mt-0.5 flex items-start gap-1.5 pl-3.5
                                 text-[11px] leading-snug text-signal"
                      title={lead.note.body}
                    >
                      <span aria-hidden className="shrink-0">
                        ✎
                      </span>
                      <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">
                        <span className="sr-only">Note: </span>
                        {lead.note.body}
                      </span>
                    </span>
                  )}
                  {/* Under the name rather than in columns of their own: the
                      call bar took that width, and these two are read once
                      before you dial, not scanned down the page. */}
                  <span className="mt-0.5 flex gap-3 pl-3.5">
                    {lead.maps_link && (
                      <a
                        href={lead.maps_link}
                        target="_blank"
                        rel="noreferrer noopener"
                        onClick={(e) => e.stopPropagation()}
                        className="text-[11px] text-faint underline decoration-dotted
                                   underline-offset-4 hover:text-ink"
                      >
                        maps
                      </a>
                    )}
                    <a
                      href={`https://www.google.com/search?q=${encodeURIComponent(
                        `${lead.name} ${lead.city}`,
                      )}`}
                      target="_blank"
                      rel="noreferrer noopener"
                      onClick={(e) => e.stopPropagation()}
                      className="text-[11px] text-faint underline decoration-dotted
                                 underline-offset-4 hover:text-ink"
                    >
                      search
                    </a>
                  </span>
                </th>

                <td className={cn("px-3 py-1.5 text-dim", strike)}>
                  {lead.area || "—"}
                </td>

                <td className="px-3 py-1.5">
                  <span className="flex items-center gap-1.5">
                    <Badge tone={webTone(lead)} title={lead.web_status ?? ""}>
                      {webLabel(lead.web_status)}
                    </Badge>
                    {lead.issues.length > 0 && (
                      <span
                        className="font-mono text-[11px] tabular text-faint"
                        title={lead.issues.join(", ")}
                      >
                        +{lead.issues.length}
                      </span>
                    )}
                  </span>
                </td>

                <td
                  className={cn(
                    "px-3 py-1.5 text-right font-mono text-[12px] tabular text-dim",
                    strike,
                  )}
                >
                  {ratingOf(lead)}
                </td>

                <td className="px-3 py-1.5 font-mono text-[12px] tabular">
                  {blocked ? (
                    <span className="text-faint italic">{blocked}</span>
                  ) : (
                    // A real tel: link. On the phone in your hand this is
                    // the dial button, and on the desktop it is at worst a
                    // number you can read out.
                    <a
                      href={`tel:+91${lead.phone_digits}`}
                      onClick={(e) => e.stopPropagation()}
                      className="flex min-h-11 items-center text-dim underline
                                 decoration-dotted underline-offset-4
                                 hover:text-signal"
                    >
                      {lead.phone}
                    </a>
                  )}
                </td>

                {/* The reason this table exists now. One press per call, and
                    the press is a row in `calls` - never an edit, which is
                    why a mis-click is undone rather than overwritten. */}
                <td className="px-3 py-1.5">
                  <CallBar lead={lead} dense onChanged={onChanged} />
                  {(() => {
                    const back = callbackLabel(calls.callback_at);
                    if (!calls.callback_at) return null;
                    return (
                      <p
                        className={cn(
                          "mt-0.5 font-mono text-[11px] tabular",
                          back.late ? "text-alarm" : "text-signal",
                        )}
                        title={`${CALL_LABEL.callback} — ${back.text}`}
                      >
                        ↻ {back.text}
                        {back.late ? ` +${back.late}d` : ""}
                      </p>
                    );
                  })()}
                </td>

                <td className="px-3 py-1.5">
                  {/* The one cell in this table you can press. It only ever
                      moves one way — a lead you queued is queued, and taking
                      it back off is a decision made on the Send page with the
                      day's list in front of you. */}
                  {queueable && !blocked ? (
                    <button
                      type="button"
                      disabled={pending === lead.place_id || listed}
                      aria-label={
                        listed
                          ? `${lead.name} is already on today's list`
                          : `Put ${lead.name} on today's list`
                      }
                      title={
                        listed
                          ? "On today's list — work it, or take it off, on the Send page"
                          : "Put this one on today's list"
                      }
                      onClick={(e) => {
                        e.stopPropagation();
                        void queue(lead);
                      }}
                      className={cn(
                        "inline-flex min-h-11 items-center gap-1.5 rounded-[3px]",
                        "border px-1.5 font-mono text-[11px] whitespace-nowrap",
                        "transition-colors duration-100",
                        "disabled:pointer-events-none",
                        listed
                          ? "border-signal/40 bg-signal/10 text-signal"
                          : status === "queued"
                            ? "border-signal/40 bg-signal/10 text-signal hover:bg-signal/20"
                            : "border-line bg-raised text-dim " +
                              "hover:border-signal/40 hover:text-signal",
                      )}
                    >
                      <span aria-hidden>{listed ? "✓" : "＋"}</span>
                      {listed ? "on today's list" : STATUS_LABEL[status]}
                    </button>
                  ) : (
                    <Badge tone={STATUS_TONE[status]}>
                      {STATUS_LABEL[status]}
                    </Badge>
                  )}
                </td>

                {/* The date and how late it is. The date alone read the same
                    whether it was due tomorrow or four days ago, which is
                    exactly how a permanently wedged follow-up hides. */}
                {(() => {
                  const due = dueLabel(lead.outreach?.next_followup_at ?? null);
                  return (
                    <td
                      className={cn(
                        "px-3 py-1.5 font-mono text-[12px] tabular",
                        due.late ? "text-alarm" : "text-faint",
                      )}
                      title={
                        due.late
                          ? `Due ${due.text} — ${due.late} day${due.late === 1 ? "" : "s"} ago`
                          : undefined
                      }
                    >
                      {due.text}
                      {due.late ? (
                        <span className="ml-1">+{due.late}d</span>
                      ) : null}
                    </td>
                  );
                })()}

                <td className="px-3 py-1.5">
                  <span className="flex items-center justify-end gap-3 whitespace-nowrap">
                    <button
                      type="button"
                      disabled={pending === lead.place_id}
                      onClick={(e) => {
                        e.stopPropagation();
                        void toggleArchive(lead);
                      }}
                      className="flex min-h-11 items-center text-[12px] text-dim
                                 underline decoration-dotted underline-offset-4
                                 hover:text-ink disabled:pointer-events-none
                                 disabled:opacity-40"
                    >
                      {lead.outreach?.archived ? "unarchive" : "archive"}
                    </button>
                    <button
                      type="button"
                      disabled={pending === lead.place_id || status === "won"}
                      title={status === "won" ? "This lead is a client" : undefined}
                      onClick={(e) => {
                        e.stopPropagation();
                        void deleteLead(lead);
                      }}
                      className="flex min-h-11 items-center text-[12px] text-alarm
                                 underline decoration-dotted underline-offset-4
                                 hover:text-ink disabled:pointer-events-none
                                 disabled:opacity-40"
                    >
                      delete
                    </button>
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
