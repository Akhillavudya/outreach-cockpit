import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { Run } from "@/lib/api";
import { elapsed, when } from "@/lib/format";
import { RUN_TONE } from "@/lib/leads";
import { cn } from "@/lib/utils";

/** Ticks once a second, and only this re-renders - not the log above it. */
function Elapsed({ run }: { run: Run }) {
  const [, tick] = useState(0);
  const live = run.status === "running";

  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [live]);

  return (
    <span className="font-mono text-[12px] tabular text-dim">
      {elapsed(run.started_at, run.finished_at)}
    </span>
  );
}

function label(run: Run): string {
  const cats = run.categories.includes("*")
    ? "all categories"
    : run.categories.join(", ");
  return `${run.city} · ${cats}`;
}

/**
 * The live log, and the numbers the run produced.
 *
 * run.py's own output is the progress bar - the plan is explicit that no new
 * instrumentation goes into it - so this shows those lines verbatim and pulls
 * only the three totals out into the summary.
 */
export function RunConsole({
  run,
  lines,
  connected,
  onCancel,
}: {
  run: Run;
  lines: string[];
  connected: boolean;
  onCancel?: () => void;
}) {
  const body = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);
  const [cancelling, setCancelling] = useState(false);
  const live = run.status === "running";

  // Stick to the bottom while following. Scrolling up turns following off,
  // because a log that yanks you back down while you are reading it is worse
  // than no autoscroll at all.
  useEffect(() => {
    const el = body.current;
    if (el && follow) el.scrollTop = el.scrollHeight;
  }, [lines, follow]);

  const onScroll = () => {
    const el = body.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 32;
    setFollow(atBottom);
  };

  const counts: [string, number | null][] = [
    ["new", run.leads_new],
    ["refreshed", run.leads_updated],
    ["on the call list", run.on_list],
  ];
  const hasCounts = counts.some(([, n]) => n !== null);

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-4 py-2.5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="font-mono text-[13px] text-signal">#{run.id}</span>
          <span className="truncate text-[13px] text-ink">{label(run)}</span>
          <span className="font-mono text-[11px] text-faint">
            started {when(run.started_at)}
          </span>
        </div>
        <div className="flex items-center gap-2.5">
          <Elapsed run={run} />
          <Badge tone={RUN_TONE[run.status]}>
            {live && (
              <span
                aria-hidden
                className={cn(
                  "h-1.5 w-1.5 rounded-full bg-signal",
                  connected && "motion-safe:animate-pulse",
                )}
              />
            )}
            {live ? (run.step ?? "running") : run.status}
          </Badge>
        </div>
      </div>

      {/* role=log with live announcements off: a scrape prints a few hundred
          lines and reading every one aloud would bury the summary below,
          which is the part that says what happened. */}
      <div
        ref={body}
        onScroll={onScroll}
        role="log"
        aria-live="off"
        aria-label={`Output of run ${run.id}`}
        tabIndex={0}
        className="h-[min(48vh,26rem)] overflow-auto bg-base px-4 py-3"
      >
        <pre className="font-mono text-[12px] leading-[1.65] whitespace-pre-wrap text-dim">
          {lines.map((text, i) => (
            <span
              key={i}
              className={cn(
                "block",
                text.startsWith("[runner]") && "text-faint italic",
                text.startsWith("$") && "text-signal",
                /\d+ new, \d+ refreshed|on the call list/.test(text) &&
                  "text-ink",
                /Traceback|Error|error:/.test(text) && "text-alarm",
              )}
            >
              {text || " "}
            </span>
          ))}
          {!lines.length && (
            <span className="text-faint">waiting for the first line…</span>
          )}
        </pre>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-2.5">
        {/* The one part a screen reader should hear: what the run produced. */}
        <p aria-live="polite" className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          {hasCounts ? (
            counts.map(([name, n]) =>
              n === null ? null : (
                <span key={name} className="font-mono text-[12px]">
                  <span className="tabular text-signal">{n}</span>{" "}
                  <span className="text-dim">{name}</span>
                </span>
              ),
            )
          ) : (
            <span className="font-mono text-[12px] text-faint">
              {live ? "no totals yet" : "this run produced no totals"}
            </span>
          )}
          {run.status === "done" && (
            <Link
              to={`/leads/${encodeURIComponent(run.city)}`}
              className="text-[12px] text-signal underline decoration-dotted underline-offset-4"
            >
              open {run.city} in Leads
            </Link>
          )}
        </p>

        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="ghost"
            aria-pressed={follow}
            onClick={() => setFollow((f) => !f)}
            className={cn(follow && "text-signal")}
          >
            {follow ? "following" : "follow"}
          </Button>
          {live && onCancel && (
            <Button
              size="sm"
              variant="danger"
              disabled={cancelling}
              onClick={() => {
                setCancelling(true);
                onCancel();
              }}
            >
              {cancelling ? "stopping…" : "Cancel"}
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
