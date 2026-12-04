import { useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import { Field, Textarea } from "@/components/ui/controls";
import type { Classification, InboxLead, ReplyLabel, ReplyResult } from "@/lib/api";
import { when } from "@/lib/format";
import { ratingOf, STATUS_LABEL, statusOf, webLabel, webTone } from "@/lib/leads";
import { cn } from "@/lib/utils";

/** What choosing this label will do, in the words the transition table uses.
 * A button that can append a do-not-call row should say so before you press
 * it, not after. */
function effect(label: ReplyLabel | null): string {
  if (!label) return "The reply is stored and the follow-up sequence stops. Nothing else changes.";
  if (label.csv === "donotcall")
    return `Ends this lead: status ${label.status}, and their number is appended to donotcall.csv so no future scrape pitches them again.`;
  if (label.csv === "clients")
    return "Ends this lead as won, and appends clients.csv so no future scrape pitches them again.";
  if (label.days)
    return `Stops the sequence and puts them back in ${label.days} days — because there is a conversation now, not a timer.`;
  return "Stops the sequence.";
}

/** The list you pick a business from: everyone you have messaged and not yet
 * closed out, most recently touched first, filtered as you type. */
function Picker({
  leads,
  onPick,
}: {
  leads: InboxLead[];
  onPick: (lead: InboxLead) => void;
}) {
  const [q, setQ] = useState("");

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return leads.slice(0, 40);
    return leads
      .filter((l) =>
        [l.name, l.area, l.city, l.phone]
          .filter(Boolean)
          .some((v) => String(v).toLowerCase().includes(needle)),
      )
      .slice(0, 40);
  }, [leads, q]);

  return (
    <div>
      <Field label="business" htmlFor="reply-search"
             hint="Everyone you've messaged and not closed out, newest first.">
        <input
          id="reply-search"
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="filter by name, area or number"
          className="h-11 w-full rounded-[4px] border border-line bg-raised px-3
                     text-sm text-ink transition-colors duration-100
                     hover:border-faint"
        />
      </Field>

      {leads.length === 0 ? (
        <p className="mt-3 text-[13px] text-faint">
          Nothing has been messaged yet, so there is nothing that could have
          replied. Work a day on the Send page first.
        </p>
      ) : (
        <ol className="mt-3 max-h-64 overflow-y-auto rounded-[4px] border border-line">
          {shown.map((lead) => (
            <li key={lead.place_id}>
              <button
                type="button"
                onClick={() => onPick(lead)}
                className="flex min-h-11 w-full items-center gap-2.5 border-b border-line
                           px-3 py-1.5 text-left text-[13px] text-dim
                           transition-colors duration-100 last:border-b-0
                           hover:bg-raised hover:text-ink"
              >
                <span className="min-w-0 flex-1 truncate">{lead.name}</span>
                {(lead.replies ?? 0) > 0 && (
                  <span
                    title={`${lead.replies} reply logged`}
                    className="shrink-0 font-mono text-[10px] text-signal"
                  >
                    ↩{lead.replies}
                  </span>
                )}
                <span className="shrink-0 font-mono text-[11px] tabular text-faint">
                  {when(lead.outreach?.last_touch_at ?? null)}
                </span>
              </button>
            </li>
          ))}
          {shown.length === 0 && (
            <li className="px-3 py-2.5 text-[13px] text-faint">
              Nothing matches “{q}”.
            </li>
          )}
        </ol>
      )}
    </div>
  );
}

/**
 * Paste a reply, read it, decide, log it.
 *
 * The order matters and the page enforces it. Reading is a suggestion and
 * writes nothing; the label that gets applied is the one selected here when
 * you press Log, which may be none at all. Three of the six end a lead
 * permanently and write a file the next scrape reads back, so nothing on this
 * card happens on the model's say-so.
 */
export function ReplyComposer({
  leads,
  labels,
  busy,
  hasKey,
  onRead,
  onLog,
}: {
  leads: InboxLead[];
  labels: ReplyLabel[];
  busy: string | null;
  hasKey: boolean;
  onRead: (text: string) => Promise<Classification | null>;
  onLog: (
    placeId: string,
    text: string,
    label: string | null,
  ) => Promise<ReplyResult | null>;
}) {
  const [lead, setLead] = useState<InboxLead | null>(null);
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [read, setRead] = useState<Classification | null>(null);
  const [done, setDone] = useState<{ result: ReplyResult; name: string } | null>(
    null,
  );
  const box = useRef<HTMLTextAreaElement>(null);

  const label = labels.find((l) => l.key === chosen) ?? null;
  const proposed = labels.find((l) => l.key === read?.label) ?? null;

  function reset() {
    setText("");
    setChosen(null);
    setRead(null);
  }

  async function doRead() {
    const answer = await onRead(text);
    if (!answer) return;
    setRead(answer);
    // The model's pick lands in the chips as a selection you can change or
    // clear — not as a decision already taken.
    setChosen(answer.label);
  }

  async function doLog() {
    if (!lead || !text.trim()) return;
    const result = await onLog(lead.place_id, text, chosen);
    if (!result) return;
    setDone({ result, name: lead.name });
    reset();
    setLead(null);
  }

  return (
    // min-w-0: as a grid child this would otherwise be sized to its
    // min-content, and one long business name in a truncating row would push
    // the whole page sideways on a phone rather than being truncated.
    <Card className="min-w-0">
      <CardHead
        title="log a reply"
        aside={
          lead && (
            <Button variant="ghost" onClick={() => setLead(null)} className="px-2">
              change business
            </Button>
          )
        }
      />
      <CardBody className="space-y-4">
        {done && (
          <p
            role="status"
            className="rounded-[4px] border border-jade/40 bg-jade/10 px-3 py-2.5
                       text-[13px] text-jade"
          >
            Logged against <span className="font-medium">{done.name}</span> — now{" "}
            {STATUS_LABEL[done.result.status]}
            {done.result.csv?.added
              ? `, appended to ${done.result.csv.file}.csv`
              : ""}
            {done.result.next_followup_at
              ? `, back on ${done.result.next_followup_at}`
              : ", sequence stopped"}
            .
          </p>
        )}

        {!lead ? (
          <Picker leads={leads} onPick={(l) => { setLead(l); setDone(null); }} />
        ) : (
          <>
            <div>
              <h3 className="text-[15px] leading-snug font-semibold tracking-tight text-ink">
                {lead.name}
              </h3>
              <p className="mt-0.5 truncate text-[12px] text-dim">
                {[lead.area, lead.city, lead.category].filter(Boolean).join(" · ")}
              </p>
              <p className="mt-2 flex flex-wrap items-center gap-1.5">
                <Badge tone={webTone(lead)} title={lead.web_status ?? ""}>
                  {webLabel(lead.web_status)}
                </Badge>
                <Badge>{STATUS_LABEL[statusOf(lead)]}</Badge>
                <Badge>
                  <span className="tabular">
                    {lead.outreach?.attempts ?? 0} sent
                  </span>
                </Badge>
                {(lead.rating || lead.reviews) && <Badge>{ratingOf(lead)}</Badge>}
              </p>
            </div>

            {lead.last_out && (
              <div>
                <p className="eyebrow mb-1.5">last thing you sent them</p>
                <p className="rounded-[4px] border border-line bg-raised px-3 py-2.5
                              text-[13px] leading-relaxed whitespace-pre-wrap text-dim">
                  {lead.last_out}
                </p>
              </div>
            )}

            <div>
              <label htmlFor="reply-text" className="eyebrow">
                their reply
              </label>
              <Textarea
                id="reply-text"
                ref={box}
                rows={4}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="paste what they wrote, exactly as they wrote it"
                className="mt-1.5"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                onClick={doRead}
                disabled={!text.trim() || busy !== null || !hasKey}
                title={
                  hasKey
                    ? "Ask Gemini what this reply means. Writes nothing."
                    : "No Gemini key — pick a label yourself"
                }
              >
                {busy === "read" ? "reading…" : "Read it"}
              </Button>
              {read && (
                <p className="text-[13px] text-dim">
                  {proposed ? (
                    <>
                      reads as{" "}
                      <span className="text-signal">{proposed.label}</span>
                    </>
                  ) : (
                    <span className="text-signal">won't commit — you decide</span>
                  )}
                  {read.reason && (
                    <span className="text-faint"> · {read.reason}</span>
                  )}
                </p>
              )}
            </div>

            <fieldset>
              <legend className="eyebrow mb-2">
                what it means — you decide, not the model
              </legend>
              <div className="flex flex-wrap gap-1.5">
                {labels.map((l) => {
                  const on = chosen === l.key;
                  return (
                    <button
                      key={l.key}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setChosen(on ? null : l.key)}
                      title={effect(l)}
                      className={cn(
                        "inline-flex min-h-11 items-center gap-2 rounded-[4px] border px-3",
                        "text-[13px] transition-colors duration-100",
                        on
                          ? l.csv === "donotcall"
                            ? "border-alarm/60 bg-alarm/12 text-alarm"
                            : "border-signal/60 bg-signal/12 text-signal"
                          : "border-line bg-raised text-dim hover:border-faint hover:text-ink",
                      )}
                    >
                      <span
                        aria-hidden
                        className={cn(
                          "h-3.5 w-[3px] rounded-[1px]",
                          on
                            ? l.csv === "donotcall"
                              ? "bg-alarm"
                              : "bg-signal"
                            : "bg-line",
                        )}
                      />
                      {l.label}
                      {l.key === read?.label && (
                        <span className="font-mono text-[10px] text-faint">
                          read
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
              <p className="mt-2 text-[12px] text-faint">
                {effect(label)}
                {label && " Press a chosen label again to clear it."}
              </p>
            </fieldset>

            <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
              <Button
                variant="primary"
                onClick={doLog}
                disabled={!text.trim() || busy !== null}
              >
                {busy === "log" ? "logging…" : "Log reply"}
              </Button>
              <Button variant="ghost" onClick={reset} disabled={busy !== null}>
                Clear
              </Button>
            </div>
          </>
        )}
      </CardBody>
    </Card>
  );
}
