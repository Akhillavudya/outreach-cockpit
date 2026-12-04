import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CallBar } from "@/components/CallBar";
import { NoteBox } from "@/components/NoteBox";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, type LeadDetail } from "@/lib/api";
import { when } from "@/lib/format";
import {
  CALL_GLYPH,
  CALL_LABEL,
  CALL_TONE,
  callbackLabel,
  callsOf,
} from "@/lib/calls";
import {
  day,
  ratingOf,
  statusOf,
  STATUS_LABEL,
  STATUS_TONE,
  webLabel,
  webTone,
} from "@/lib/leads";
import { cn } from "@/lib/utils";

/** Everything the API knows about one lead, fetched when it opens.
 *
 * `reload` is what the call bar calls after a press. Deliberately a re-read
 * rather than a local edit: this panel shows what the database says, and a
 * dial that failed to record must not leave a screen claiming it did. */
function useLeadDetail(placeId: string | null) {
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Bumped by `reload`, so the fetch below is the only place that fetches.
  const [key, setKey] = useState(0);
  const reload = useCallback(() => setKey((k) => k + 1), []);

  useEffect(() => {
    if (!placeId) return;
    let live = true;
    setError(null);
    api.leads
      .detail(placeId)
      .then((l) => live && setLead(l))
      .catch((e: Error) => live && setError(e.message));
    // A fast click through three rows must not let the first response
    // overwrite the third.
    return () => {
      live = false;
    };
  }, [placeId, key]);

  // Clearing on the way in, not on the way back: a re-read after logging a
  // call should not blank the panel you are looking at.
  useEffect(() => {
    setLead(null);
  }, [placeId]);

  return { lead, error, reload };
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-3 py-1.5">
      <dt className="eyebrow pt-0.5">{label}</dt>
      <dd className="min-w-0 text-[13px] break-words text-ink">{children}</dd>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line px-5 py-4">
      <h3 className="eyebrow mb-2 text-faint">{title}</h3>
      {children}
    </section>
  );
}

/** Copy, and say so — a phone number that may or may not have made it to the
 * clipboard is worse than no button. */
function CopyButton({ value, label }: { value: string; label: string }) {
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!done) return;
    const t = setTimeout(() => setDone(false), 1600);
    return () => clearTimeout(t);
  }, [done]);

  return (
    <Button
      variant="ghost"
      aria-label={`Copy ${label}`}
      onClick={() =>
        navigator.clipboard
          ?.writeText(value)
          .then(() => setDone(true))
          .catch(() => setDone(false))
      }
      className={cn("px-2", done && "text-jade")}
    >
      {done ? "copied" : "copy"}
    </Button>
  );
}

/**
 * The lead, in full, in a panel over the table.
 *
 * Read-only about WhatsApp, deliberately. Sending, drafting and outcomes
 * happen on the Send page, against the day's queue and its cap; a second
 * place to message someone from is a second place for the cap to be ignored.
 *
 * The phone is the exception, because there is no cap on it and no queue to
 * ignore — a call is you, a number and a minute. So the call bar is here as
 * well as in the row, with the two things the row has no width for: the note
 * that rides along with the next dial, and the full history of every one
 * before it.
 *
 * The pinned note sits above all of that, first thing under the badges,
 * because it is the only section on this panel you read *before* you press
 * anything — "ring after 4pm" is worth nothing underneath the button you
 * already pressed at eleven. What this owes you either way is every field
 * the scrape found, without losing your position in the list behind it.
 */
export function LeadDrawer({
  placeId,
  onClose,
  onChanged,
}: {
  placeId: string | null;
  onClose: () => void;
  /** Called after a write lands here, so the list behind the panel catches
   * up too. A note typed in the drawer belongs on the row it was typed for,
   * and one that only appeared in the panel would read as a save that did
   * not take. Optional - a caller with no list to refresh omits it. */
  onChanged?: () => void;
}) {
  const { lead, error, reload } = useLeadDetail(placeId);

  /** Re-read this panel, then let the caller re-read its list. */
  const changed = useCallback(() => {
    reload();
    onChanged?.();
  }, [reload, onChanged]);
  const panel = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const open = placeId !== null;

  // Escape closes, and Tab stays inside — a panel over the page that leaks
  // focus to the rows behind it is a panel that traps a keyboard user.
  useEffect(() => {
    if (!open) return;
    closeButton.current?.focus();

    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !panel.current) return;
      const focusable = panel.current.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])',
      );
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, onClose]);

  if (!open) return null;

  const status = lead ? statusOf(lead) : "new";

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      {/* Clicking away closes. It carries no keyboard duty — Escape and the
          close button both do this, and both are reachable.

          No backdrop-filter here: over the scrolling <main> Chrome composites
          a mirrored ghost of the rows below the fold. A flat scrim costs
          nothing and renders correctly. */}
      <div
        aria-hidden
        onClick={onClose}
        className="absolute inset-0 bg-base/80"
      />

      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby="lead-drawer-title"
        className="relative flex h-dvh w-full max-w-[30rem] flex-col overflow-y-auto
                   border-l border-line bg-surface shadow-[-12px_0_32px_rgba(0,0,0,0.45)]"
      >
        <header className="sticky top-0 z-10 flex items-start justify-between gap-3
                           border-b border-line bg-surface px-5 py-3.5">
          <div className="min-w-0">
            <h2
              id="lead-drawer-title"
              className="text-[15px] leading-snug font-semibold tracking-tight text-ink"
            >
              {lead?.name ?? (error ? "Couldn't load this lead" : "Loading…")}
            </h2>
            {lead && (
              <p className="mt-0.5 truncate text-[12px] text-dim">
                {[lead.area, lead.city, lead.category]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            )}
          </div>
          <Button
            ref={closeButton}
            variant="ghost"
            onClick={onClose}
            aria-label="Close lead details"
            className="shrink-0 px-2.5"
          >
            esc ✕
          </Button>
        </header>

        {error && (
          <p role="alert" className="px-5 py-4 text-[13px] text-alarm">
            {error}
          </p>
        )}

        {lead && (
          <>
            <div className="flex flex-wrap items-center gap-1.5 px-5 py-3.5">
              <Badge tone={webTone(lead)} title={lead.web_status ?? ""}>
                {webLabel(lead.web_status)}
              </Badge>
              <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>
              {lead.chain === "Yes" && <Badge>chain</Badge>}
              {lead.closed && <Badge tone="alarm">closed</Badge>}
              {!lead.phone_digits && <Badge tone="alarm">no phone</Badge>}
              {lead.outreach?.blocked && <Badge tone="alarm">blocked me</Badge>}
              {callsOf(lead).crossed && (
                <Badge tone="alarm" title="The last call said not interested">
                  crossed out
                </Badge>
              )}
            </div>

            {/* First, and above the phone number, on purpose: this is the
                one thing on the panel you read before you dial rather than
                after. `reload` rather than a local edit, like everything
                else here — the panel shows what the database says. */}
            <Section title="note">
              <NoteBox
                placeId={lead.place_id}
                note={lead.note}
                onSaved={changed}
              />
            </Section>

            <Section title="contact">
              <dl>
                <Row label="phone">
                  {lead.phone ? (
                    <span className="flex items-center gap-1">
                      <a
                        href={`tel:+91${lead.phone_digits}`}
                        className="font-mono tabular text-signal underline
                                   decoration-dotted underline-offset-4"
                      >
                        {lead.phone}
                      </a>
                      <CopyButton value={lead.phone} label="phone number" />
                    </span>
                  ) : (
                    <span className="text-faint italic">
                      none found — this lead can't be messaged
                    </span>
                  )}
                </Row>
                {lead.call_window && (
                  <Row label="call window">
                    <span className="font-mono tabular text-dim">
                      {lead.call_window}
                    </span>
                  </Row>
                )}
                {lead.hours && <Row label="hours">{lead.hours}</Row>}
                {lead.address && (
                  <Row label="address">
                    <span className="text-dim">{lead.address}</span>
                  </Row>
                )}
              </dl>
            </Section>

            <Section title="web presence">
              <dl>
                <Row label="grade">
                  {lead.web_status ?? "ungraded"}
                  {lead.is_prospect && (
                    <span className="ml-2 text-[12px] text-signal">
                      — worth pitching
                    </span>
                  )}
                </Row>
                {lead.website && (
                  <Row label="site">
                    <a
                      href={lead.website}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="break-all text-signal underline decoration-dotted
                                 underline-offset-4"
                    >
                      {lead.website}
                    </a>
                  </Row>
                )}
                {lead.issues.length > 0 && (
                  <Row label="issues">
                    <ul className="space-y-0.5">
                      {lead.issues.map((issue) => (
                        <li key={issue} className="flex gap-2 text-dim">
                          <span aria-hidden className="text-signal">
                            ·
                          </span>
                          {issue}
                        </li>
                      ))}
                    </ul>
                  </Row>
                )}
              </dl>
            </Section>

            <Section title="reputation">
              <dl>
                <Row label="rating">
                  <span className="font-mono tabular">{ratingOf(lead)}</span>
                  <span className="ml-2 text-[12px] text-faint">
                    {lead.reviews
                      ? `${lead.reviews} review${lead.reviews === 1 ? "" : "s"}`
                      : "no reviews"}
                  </span>
                </Row>
                {lead.maps_link && (
                  <Row label="maps">
                    <a
                      href={lead.maps_link}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="text-signal underline decoration-dotted underline-offset-4"
                    >
                      open in Google Maps
                    </a>
                  </Row>
                )}
              </dl>
            </Section>

            <Section title="calls">
              <CallBar lead={lead} onChanged={changed} />

              {lead.call_log.length > 0 ? (
                <ul className="mt-3 space-y-1.5">
                  {lead.call_log.map((c) => {
                    const tone = CALL_TONE[c.outcome];
                    const back = callbackLabel(c.callback_at);
                    return (
                      <li
                        key={c.id}
                        className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5
                                   border-b border-line/60 pb-1.5 text-[13px]
                                   last:border-0"
                      >
                        <span
                          aria-hidden
                          className={cn(
                            "font-mono",
                            tone === "alarm" && "text-alarm",
                            tone === "jade" && "text-jade",
                            tone === "signal" && "text-signal",
                            tone === "neutral" && "text-faint",
                          )}
                        >
                          {CALL_GLYPH[c.outcome]}
                        </span>
                        <span className="text-ink">{CALL_LABEL[c.outcome]}</span>
                        {c.callback_at && (
                          <span className="font-mono text-[12px] tabular text-signal">
                            → {back.text}
                          </span>
                        )}
                        {c.note && (
                          <span className="min-w-0 text-dim">“{c.note}”</span>
                        )}
                        <span className="ml-auto font-mono text-[11px] tabular text-faint">
                          {when(c.created_at)}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="mt-3 text-[13px] text-faint">
                  Nobody has rung this business yet. Pressing one of the four
                  above records a dial — including “not picked”, which is most
                  of them and is what the daily tally is counting.
                </p>
              )}
            </Section>

            <Section title="outreach">
              <dl>
                <Row label="status">{STATUS_LABEL[status]}</Row>
                <Row label="attempts">
                  <span className="font-mono tabular">
                    {lead.outreach?.attempts ?? 0}
                  </span>
                </Row>
                <Row label="last touch">
                  <span className="font-mono tabular text-dim">
                    {when(lead.outreach?.last_touch_at ?? null)}
                  </span>
                </Row>
                <Row label="next">
                  <span className="font-mono tabular text-dim">
                    {day(lead.outreach?.next_followup_at ?? null)}
                  </span>
                </Row>
              </dl>

              {lead.messages.length > 0 ? (
                <ul className="mt-3 space-y-2">
                  {lead.messages.map((m) => (
                    <li
                      key={m.id}
                      className={cn(
                        "rounded-[4px] border px-3 py-2 text-[13px]",
                        m.direction === "out"
                          ? "border-line bg-raised text-dim"
                          : "border-signal/40 bg-signal/10 text-ink",
                      )}
                    >
                      <p className="mb-1 flex items-center justify-between gap-2
                                    font-mono text-[11px] text-faint">
                        <span>{m.direction === "out" ? "sent" : "reply"}</span>
                        <span className="tabular">{when(m.created_at)}</span>
                      </p>
                      <p className="whitespace-pre-wrap">{m.body}</p>
                      {m.classified && (
                        <p className="mt-1.5">
                          <Badge>{m.classified}</Badge>
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-[13px] text-faint">
                  Nothing sent to this business yet. Messages are sent from the{" "}
                  <a
                    href="/send"
                    className="text-dim underline decoration-dotted underline-offset-4
                               hover:text-ink"
                  >
                    Send
                  </a>{" "}
                  page; this panel only reads.
                </p>
              )}
            </Section>

            <Section title="provenance">
              <dl className="font-mono text-[12px]">
                <Row label="first seen">
                  <span className="tabular text-dim">{day(lead.first_seen)}</span>
                </Row>
                <Row label="updated">
                  <span className="tabular text-dim">{day(lead.last_updated)}</span>
                </Row>
                <Row label="lead id">
                  <span className="text-faint">{lead.lead_id}</span>
                </Row>
                <Row label="place id">
                  <span className="break-all text-faint">{lead.place_id}</span>
                </Row>
              </dl>
            </Section>
          </>
        )}
      </div>
    </div>
  );
}
