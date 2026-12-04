import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { QueueRail } from "@/components/QueueRail";
import { SendCard } from "@/components/SendCard";
import { TallyStrip } from "@/components/TallyStrip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import { Check } from "@/components/ui/controls";
import type { LanguageKey, Queue, QueueItem } from "@/lib/api";
import { useMeta } from "@/lib/useMeta";
import { useQueue } from "@/lib/useQueue";

/** The language picked last, so it survives a reload. A preference about how
 * you write, not a fact about a lead, so it lives in the browser rather than
 * in the database. */
const LANG_KEY = "cockpit.language";

/** Where the keyboard shortcuts must not fire, because you're typing. */
function typing(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  return (
    el.tagName === "TEXTAREA" ||
    el.tagName === "INPUT" ||
    el.isContentEditable === true
  );
}

function firstPending(items: QueueItem[], from = 0): QueueItem | null {
  return (
    items.slice(from).find((i) => i.state === "pending") ??
    items.find((i) => i.state === "pending") ??
    null
  );
}

/** Why the cap is what it is, in a sentence, because "25" on its own is the
 * kind of number you spend an evening reverse-engineering. */
function capExplanation(q: Queue): string {
  const { health } = q;
  if (health.held)
    return `Held at ${q.base}/day: ${Math.round(health.rate * 100)}% of the ` +
      `last ${health.sends} businesses blocked you or said no, over the ` +
      `${Math.round(health.threshold * 100)}% line.`;
  // A gap long enough to reset the ramp is worth saying out loud — otherwise
  // the cap drops back to base and looks like something broke.
  if (q.rested)
    return `Back to the starting ${q.base}/day: nothing has gone out for ` +
      `${q.idle_days} days, and the ramp starts over after ${q.gap_days}.`;
  if (q.cap >= q.ceiling) return `At the ceiling of ${q.ceiling}/day.`;
  if (q.weeks === 0)
    return `Starting pace: ${q.base}/day, +${q.step} after a week you work.`;
  // "weeks" is weeks you actually sent in, not weeks elapsed. Said that way
  // because the ramp is earned rather than granted by the calendar.
  return `${q.base} + ${q.weeks} week${q.weeks === 1 ? "" : "s"} worked × ` +
    `${q.step}, ceiling ${q.ceiling}.`;
}

export function Send() {
  const { meta, reload } = useMeta();
  const q = useQueue(reload);
  const { queue, busy, error } = q;

  const [cursor, setCursor] = useState<string | null>(null);
  // Edits live here, keyed by lead, so arrowing away and back doesn't throw
  // away what you rewrote.
  const [bodies, setBodies] = useState<Record<string, string>>({});
  const [override, setOverride] = useState(false);
  const [language, setLanguage] = useState<LanguageKey | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const drafting = useRef<Set<string>>(new Set());

  const languages = useMemo(
    () => queue?.languages ?? meta?.languages ?? [],
    [queue, meta],
  );

  // Whatever you chose last, then whatever config.yaml says. Read once the
  // server has told us which keys are real, so a stale localStorage value
  // from an older build can't select something that no longer exists.
  useEffect(() => {
    if (language !== null || !languages.length) return;
    const stored = localStorage.getItem(LANG_KEY) as LanguageKey | null;
    const fallback = queue?.default_language ?? meta?.default_language;
    setLanguage(
      (languages.some((l) => l.key === stored) && stored) ||
        fallback ||
        languages[0].key,
    );
  }, [language, languages, queue?.default_language, meta?.default_language]);

  const pickLanguage = useCallback((next: LanguageKey) => {
    setLanguage(next);
    localStorage.setItem(LANG_KEY, next);
  }, []);

  const items = useMemo(() => queue?.items ?? [], [queue]);
  const index = items.findIndex((i) => i.lead.place_id === cursor);
  const item = index >= 0 ? items[index] : null;

  // Land on the first thing still to do, and follow the queue if the one you
  // were on disappears (an outcome can take a lead off the list).
  useEffect(() => {
    if (!items.length) {
      setCursor(null);
      return;
    }
    if (cursor && items.some((i) => i.lead.place_id === cursor)) return;
    setCursor((firstPending(items) ?? items[0]).lead.place_id);
  }, [items, cursor]);

  // Seed the boxes from the stored drafts, but never over an edit in
  // progress: a rewrite you made and hadn't sent must survive the queue
  // being re-read, which happens after every action.
  useEffect(() => {
    setBodies((b) => {
      const seeded = { ...b };
      let changed = false;
      for (const i of items) {
        const id = i.lead.place_id;
        if (i.draft && seeded[id] === undefined) {
          seeded[id] = i.draft.body;
          changed = true;
        }
      }
      return changed ? seeded : b;
    });
  }, [items]);

  const body = item ? (bodies[item.lead.place_id] ?? "") : "";
  const setBody = useCallback(
    (next: string) => {
      if (!item) return;
      setBodies((b) => ({ ...b, [item.lead.place_id]: next }));
    },
    [item],
  );

  /**
   * Write the message for one lead, in the language currently chosen.
   *
   * Only ever called from the button (or its G shortcut). Nothing drafts
   * because you arrived at a card: a message is a Gemini call and a decision
   * about what to say, and arrowing down the rail to see who is on today's
   * list should cost neither.
   */
  const generate = useCallback(
    async (placeId: string) => {
      if (drafting.current.has(placeId) || !language) return;
      drafting.current.add(placeId);
      const message = await q.draft(placeId, language);
      drafting.current.delete(placeId);
      if (message !== null) setBodies((b) => ({ ...b, [placeId]: message }));
    },
    [q, language],
  );

  const move = useCallback(
    (delta: number) => {
      if (index < 0) return;
      const next = items[Math.min(items.length - 1, Math.max(0, index + delta))];
      if (next) setCursor(next.lead.place_id);
    },
    [index, items],
  );

  const advance = useCallback(() => {
    const next = firstPending(items, index + 1);
    setCursor(next ? next.lead.place_id : (items[index]?.lead.place_id ?? null));
  }, [items, index]);

  // The cap is judged on messages that actually left, not on queue rows that
  // got flipped. Any send whose row didn't flip was invisible to the old
  // count, and it restarted at zero at midnight — mid-sitting, since the
  // first three messages this database ever recorded are stamped 01:23.
  // `messages_sent` is the record; `progress.sent` is the plan.
  const sent = Math.max(
    queue?.progress.messages_sent ?? 0,
    queue?.progress.sent ?? 0,
  );
  const cap = queue?.cap ?? meta?.daily_cap ?? 25;
  const overCap = sent >= cap;
  const capReached = overCap && !override;

  const doSend = useCallback(async () => {
    if (!item || capReached || !body.trim()) return;
    // A card whose row has already gone out can only be a second message to
    // that business — a correction. It is recorded and it counts against the
    // cap, but it is not message 2 of 3, so the cadence does not move.
    const correction = item.state === "sent";
    if (await q.send(item.lead.place_id, body, correction)) advance();
  }, [item, body, capReached, q, advance]);

  const doSkip = useCallback(async () => {
    if (!item) return;
    if (await q.skip(item.lead.place_id)) advance();
  }, [item, q, advance]);

  const doOutcome = useCallback(
    async (key: string) => {
      if (!item) return;
      if (await q.outcome(item.lead.place_id, key)) advance();
    },
    [item, q, advance],
  );

  // S sent · K skip · G regenerate · arrows move. Never while typing, and
  // Escape leaves the box so they become available again.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && typing(e.target)) {
        (e.target as HTMLElement).blur();
        return;
      }
      if (typing(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (!item) return;
      const key = e.key.toLowerCase();
      if (key === "s") {
        e.preventDefault();
        void doSend();
      } else if (key === "k") {
        e.preventDefault();
        void doSkip();
      } else if (key === "g") {
        e.preventDefault();
        void generate(item.lead.place_id);
      } else if (e.key === "ArrowRight" || key === "j") {
        e.preventDefault();
        move(1);
      } else if (e.key === "ArrowLeft" || key === "l") {
        e.preventDefault();
        move(-1);
      } else if (key === "e") {
        e.preventDefault();
        box.current?.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [item, doSend, doSkip, generate, move]);

  if (q.loading) {
    return <p className="text-[13px] text-dim">Reading today's list…</p>;
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">Send</h1>
          <p className="mt-0.5 text-[13px] text-dim">
            One at a time. Nothing here sends anything — you press send in
            WhatsApp, then you tell this page you did.
          </p>
          {/* How the drafts sign themselves. Shown because it comes from
              config.yaml, and a wrong name is worth catching before it goes
              out rather than after. The three lines are joined with dots
              here — the message itself puts them on separate lines. */}
          {meta?.sender && (
            <p className="mt-1 text-[12px] text-faint">
              Every message ends{" "}
              <span className="text-dim">
                {meta.sender.signoff.split("\n").join(" · ")}
              </span>
              . Change it in <code>config.yaml</code>.
            </p>
          )}
        </div>
        <div className="flex items-center gap-4">
          <p className="flex items-baseline gap-2">
            <span className="font-mono text-xl tabular text-ink">
              {sent}
              <span className="text-faint">/{cap}</span>
            </span>
            <span className="eyebrow">today</span>
          </p>
          <TallyStrip
            sent={sent}
            skipped={queue?.progress.skipped ?? 0}
            cap={cap}
          />
        </div>
      </header>

      {/* A Gemini failure arrives as one long line of JSON, and the unbroken
          tokens in it drag the whole page sideways if left to lay out. */}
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
          No Gemini key, so nothing can be drafted. Set{" "}
          <code>GEMINI_API_KEY</code> in <code>.env</code> and restart. You can
          still type a message yourself and record it.
        </p>
      )}

      {queue && queue.health.held && (
        <p
          role="status"
          className="rounded-card border border-alarm/40 bg-alarm/10 px-4 py-3
                     text-[13px] text-alarm"
        >
          {capExplanation(queue)} The ramp is paused until that comes down.
        </p>
      )}

      {items.length === 0 ? (
        <Card>
          <CardBody className="space-y-4 py-10 text-center">
            <p className="text-[15px] text-ink">
              Today's list hasn't been built.
            </p>
            <p className="mx-auto max-w-md text-[13px] text-dim">
              Building it takes the follow-ups that are due first, then the
              best new leads, up to {cap} for the day.
              {queue ? ` ${capExplanation(queue)}` : ""}
            </p>
            <Button
              variant="primary"
              onClick={q.build}
              disabled={busy !== null}
              className="mx-auto"
            >
              {busy === "build" ? "building…" : `Build today's queue`}
            </Button>
            <p className="mx-auto max-w-md text-[13px] text-faint">
              Or pick the businesses yourself: every new lead in{" "}
              <NavLink
                to="/leads"
                className="text-signal underline decoration-dotted underline-offset-4"
              >
                Leads
              </NavLink>{" "}
              has a queue button in its outreach column.
            </p>
          </CardBody>
        </Card>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_19rem]">
          <div className="min-w-0 space-y-4">
            {/* Stays up while the override is on, not only while it is off.
                A guard you can switch off invisibly is not a guard. */}
            {overCap && (
              <div
                role="status"
                className={
                  override
                    ? "rounded-card border border-alarm/50 bg-alarm/10 px-4 py-3"
                    : "rounded-card border border-signal/40 bg-signal/10 px-4 py-3"
                }
              >
                <p
                  className={`text-[13px] ${override ? "text-alarm" : "text-signal"}`}
                >
                  {override
                    ? `Past today's cap — ${sent} sent against a cap of ${cap}, and the guard is off.`
                    : `${sent} of ${cap} sent — that's today's cap.`}
                </p>
                <Check
                  id="cap-override"
                  label="Send past the cap anyway"
                  hint="a new number that blasts gets reported"
                  checked={override}
                  onChange={setOverride}
                />
              </div>
            )}

            {item ? (
              <SendCard
                item={item}
                total={items.length}
                body={body}
                onBody={setBody}
                outcomes={queue?.outcomes ?? []}
                languages={languages}
                language={language ?? "hinglish"}
                onLanguage={pickLanguage}
                canDraft={Boolean(meta?.gemini_key)}
                scheme={queue?.link_scheme ?? "web"}
                maxTouches={queue?.max_touches ?? 3}
                busy={busy}
                capReached={capReached}
                onSent={doSend}
                onSkip={doSkip}
                onGenerate={() => generate(item.lead.place_id)}
                onOutcome={doOutcome}
                boxRef={box}
              />
            ) : (
              <Card>
                <CardBody className="py-10 text-center text-[13px] text-dim">
                  Nothing left pending today.
                </CardBody>
              </Card>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <Button
                onClick={() => move(-1)}
                disabled={index <= 0}
                aria-label="Previous lead"
              >
                ← prev
              </Button>
              <Button
                onClick={() => move(1)}
                disabled={index < 0 || index >= items.length - 1}
                aria-label="Next lead"
              >
                next →
              </Button>
              <span className="ml-auto font-mono text-[11px] text-faint">
                S sent · K skip · G generate · E edit · ← → move
              </span>
            </div>
          </div>

          <Card className="min-w-0 self-start overflow-hidden">
            <CardHead
              title={`today · ${queue?.day ?? ""}`}
              aside={
                <span className="flex items-center gap-1.5">
                  <Badge tone="jade">
                    <span className="tabular">{sent}</span> sent
                  </Badge>
                  <Badge>
                    <span className="tabular">
                      {queue?.progress.pending ?? 0}
                    </span>{" "}
                    left
                  </Badge>
                </span>
              }
            />
            <QueueRail
              items={items}
              current={cursor}
              onPick={(id) => setCursor(id)}
              onRemove={(id) => void q.remove(id)}
              busy={busy !== null}
            />
            <div className="flex flex-wrap gap-2 border-t border-line px-3 py-3">
              <Button
                onClick={() => q.draftAhead(5, language ?? undefined)}
                disabled={busy !== null || !meta?.gemini_key}
                title="Write the next five messages now, so the cards are ready"
              >
                {busy === "draftAhead" ? "writing…" : "Draft ahead 5"}
              </Button>
              <Button onClick={q.build} disabled={busy !== null}>
                {busy === "build" ? "topping up…" : "Top up"}
              </Button>
              <Button
                variant="ghost"
                onClick={q.clear}
                disabled={busy !== null}
                title="Discard everything not yet sent and start the day again"
              >
                {busy === "clear" ? "clearing…" : "Reset"}
              </Button>
            </div>
            {queue && (
              <p className="border-t border-line px-3 py-2.5 text-[11px] text-faint">
                {capExplanation(queue)}
              </p>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
