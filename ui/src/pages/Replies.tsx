import { Link } from "react-router-dom";
import { ReplyComposer } from "@/components/ReplyComposer";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import type { InboxLead, LoggedReply } from "@/lib/api";
import { when } from "@/lib/format";
import { STATUS_LABEL, STATUS_TONE } from "@/lib/leads";
import { useMeta } from "@/lib/useMeta";
import { useReplies } from "@/lib/useReplies";

/**
 * A follow-up that is due.
 *
 * Overdue is said in words, not only in colour — "3 days late" is the thing
 * you act on. `overdue_days` is computed on the server by the same function
 * the Send queue uses, so the two pages cannot arrive at different answers
 * about the same lead.
 *
 * The line under the name is the other half of A4. This list and the Send
 * queue are separate queries over the same rows, and neither used to admit
 * the other existed — the same business appeared in both, working one didn't
 * clear the other, and it read as two competing queues. Saying "on today's
 * list" here, with a link straight to it, makes it one list with two doors.
 */
function Due({ lead }: { lead: InboxLead }) {
  const late = lead.overdue_days ?? 0;
  const onQueue = lead.on_queue ?? false;
  const sentToday = lead.sent_today ?? false;

  return (
    <li className="flex min-h-11 items-center gap-2.5 border-b border-line px-3 py-2
                   text-[13px] last:border-b-0">
      <span className="min-w-0 flex-1">
        <span className="block truncate text-ink">{lead.name}</span>
        <span className="block truncate text-[12px] text-faint">
          {[lead.area, lead.city].filter(Boolean).join(" · ")}
          {sentToday ? (
            <span className="text-jade"> · sent today</span>
          ) : onQueue ? (
            <>
              {" · "}
              <Link
                to="/send"
                className="text-signal underline decoration-dotted underline-offset-2"
              >
                on today&rsquo;s list
              </Link>
            </>
          ) : null}
        </span>
      </span>
      <span className="shrink-0 font-mono text-[11px] tabular text-signal"
            title={`Message ${(lead.outreach?.attempts ?? 0) + 1}`}>
        ↻{(lead.outreach?.attempts ?? 0) + 1}
      </span>
      <span
        className={
          "w-20 shrink-0 text-right font-mono text-[11px] tabular " +
          (late > 0 ? "text-alarm" : "text-dim")
        }
      >
        {late > 0 ? `${late}d late` : "today"}
      </span>
    </li>
  );
}

function Logged({ reply }: { reply: LoggedReply }) {
  return (
    <li className="border-b border-line px-3 py-2.5 last:border-b-0">
      <p className="flex items-baseline justify-between gap-2">
        <span className="min-w-0 truncate text-[13px] text-ink">
          {reply.name ?? reply.place_id}
        </span>
        <span className="shrink-0 font-mono text-[11px] tabular text-faint">
          {when(reply.created_at)}
        </span>
      </p>
      <p className="mt-1 text-[13px] leading-relaxed whitespace-pre-wrap text-dim">
        {reply.body}
      </p>
      <p className="mt-1.5 flex flex-wrap items-center gap-1.5">
        {reply.classified ? (
          <Badge tone="signal">{reply.classified}</Badge>
        ) : (
          <Badge>unlabelled</Badge>
        )}
        <Badge tone={STATUS_TONE[reply.status]}>
          {STATUS_LABEL[reply.status]}
        </Badge>
      </p>
    </li>
  );
}

/**
 * Replies.
 *
 * WhatsApp is where the conversation happens; this page is the ledger of it.
 * Paste what came back, let it be read, decide what it means, and the
 * follow-up sequence stops — plus, on the right, the follow-ups that are due
 * so you can see what today owes before you start pasting.
 */
export function Replies() {
  const { meta, reload } = useMeta();
  const { inbox, loading, error, busy, read, log } = useReplies(reload);

  if (loading) {
    return <p className="text-[13px] text-dim">Reading the inbox…</p>;
  }

  const due = inbox?.due ?? [];
  const recent = inbox?.recent ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">Replies</h1>
          <p className="mt-0.5 max-w-xl text-[13px] text-dim">
            Paste what they wrote back. It gets read, you confirm what it
            means, and the follow-up sequence stops — a business that answered
            must never get “message 2 of 3” three days later.
          </p>
        </div>
        <p className="flex items-center gap-2">
          <Badge tone={due.length ? "signal" : "neutral"}>
            <span className="tabular">{due.length}</span> due today
          </Badge>
          <Badge>
            <span className="tabular">{recent.length}</span> logged
          </Badge>
        </p>
      </header>

      {/* A provider error arrives as one long line of JSON with unbreakable
          tokens in it. Left alone it pushes the whole page sideways, so it
          wraps anywhere and is capped at a few lines with its own scroll. */}
      {error && (
        <p
          role="alert"
          className="max-h-40 overflow-y-auto rounded-card border border-alarm/40
                     bg-alarm/10 px-4 py-3 text-[13px] break-words text-alarm
                     [overflow-wrap:anywhere]"
        >
          {error}
        </p>
      )}

      {!meta?.gemini_key && (
        <p className="rounded-card border border-signal/40 bg-signal/10 px-4 py-3
                      text-[13px] text-signal">
          No Gemini key, so nothing can be read for you. Set{" "}
          <code>GEMINI_API_KEY</code> in <code>.env</code> and restart. Logging
          a reply and picking its label yourself works either way — that part
          never needed the model.
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <ReplyComposer
          leads={inbox?.awaiting ?? []}
          labels={inbox?.labels ?? []}
          busy={busy}
          hasKey={Boolean(meta?.gemini_key)}
          onRead={read}
          onLog={log}
        />

        <div className="min-w-0 space-y-5">
          <Card className="overflow-hidden">
            <CardHead
              title="follow-ups due"
              aside={
                <span className="font-mono text-[11px] tabular text-faint">
                  {inbox?.day ?? ""}
                </span>
              }
            />
            {due.length ? (
              <ol className="max-h-80 overflow-y-auto">
                {due.map((lead) => (
                  <Due key={lead.place_id} lead={lead} />
                ))}
              </ol>
            ) : (
              <CardBody className="text-[13px] text-faint">
                Nothing is owed a follow-up today. They are worked from the{" "}
                <Link
                  to="/send"
                  className="text-dim underline decoration-dotted underline-offset-4
                             hover:text-ink"
                >
                  Send
                </Link>{" "}
                page, which puts them ahead of new leads.
              </CardBody>
            )}
          </Card>

          <Card className="overflow-hidden">
            <CardHead title="logged replies" />
            {recent.length ? (
              <ol className="max-h-[28rem] overflow-y-auto">
                {recent.map((reply) => (
                  <Logged key={reply.id} reply={reply} />
                ))}
              </ol>
            ) : (
              <CardBody className="text-[13px] text-faint">
                Nothing pasted in yet. What lands here is only ever what you
                pasted — this app has no way to read your WhatsApp.
              </CardBody>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
