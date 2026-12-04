import { useEffect, useState, type Ref } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, Textarea } from "@/components/ui/controls";
import {
  api,
  type LanguageKey,
  type LanguageOption,
  type LinkScheme,
  type OutcomeOption,
  type QueueItem,
  type WhatsAppLinks,
} from "@/lib/api";
import { ratingOf, webLabel, webTone } from "@/lib/leads";
import { cn } from "@/lib/utils";

/** A cold WhatsApp message longer than a phone screen gets ignored. Not a
 * limit — you can send whatever you like — but the number turns amber so the
 * decision is a decision. */
const LONG = 480;

const NO_LINKS: WhatsAppLinks = { web: "", whatsapp: "", "wa.me": "" };

/** What each scheme is called where you can see it, so the fallback line
 * names a place rather than a URL scheme. */
const SCHEME_NAME: Record<LinkScheme, string> = {
  web: "WhatsApp Web",
  whatsapp: "WhatsApp Desktop",
  "wa.me": "wa.me",
};

/**
 * Every deep link for whatever is currently in the box.
 *
 * Real anchors, not a click handler that navigates after an await: a
 * `whatsapp://` navigation issued from an async callback is exactly the shape
 * a browser blocks. Debounced, because this fires on every keystroke and the
 * server is normalising a phone number each time.
 */
function useDeepLinks(placeId: string, body: string) {
  const [links, setLinks] = useState<WhatsAppLinks>(NO_LINKS);

  useEffect(() => {
    if (!body.trim()) {
      setLinks(NO_LINKS);
      return;
    }
    let live = true;
    const t = setTimeout(() => {
      api.leads
        .links(placeId, body)
        .then((l) => live && setLinks(l))
        .catch(() => live && setLinks(NO_LINKS));
    }, 250);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [placeId, body]);

  return links;
}

/** The keyboard hint on a button. Shown, not hidden in a help panel — a
 * shortcut nobody can see is a shortcut nobody uses. */
function Key({ children }: { children: string }) {
  return (
    <kbd
      aria-hidden
      className="rounded-[3px] border border-current/30 px-1 font-mono
                 text-[10px] leading-4 opacity-70"
    >
      {children}
    </kbd>
  );
}

/** The concrete things the message is allowed to be built from. Same list the
 * generator gets, shown here so you can see what makes this message
 * unsendable to anyone else. */
function Facts({ item }: { item: QueueItem }) {
  const { lead } = item;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Badge tone={webTone(lead)} title={lead.web_status ?? ""}>
        {webLabel(lead.web_status)}
      </Badge>
      {lead.area && <Badge>{lead.area}</Badge>}
      {(lead.rating || lead.reviews) && <Badge>{ratingOf(lead)}</Badge>}
      {lead.issues.map((issue) => (
        <Badge key={issue} tone="signal">
          {issue}
        </Badge>
      ))}
      {lead.chain === "Yes" && <Badge tone="alarm">chain</Badge>}
    </div>
  );
}

export function SendCard({
  item,
  total,
  body,
  onBody,
  outcomes,
  languages,
  language,
  onLanguage,
  canDraft,
  scheme,
  maxTouches,
  busy,
  capReached,
  onSent,
  onSkip,
  onGenerate,
  onOutcome,
  boxRef,
}: {
  item: QueueItem;
  total: number;
  body: string;
  onBody: (next: string) => void;
  outcomes: OutcomeOption[];
  /** The three the prompt enforces, straight from the server. */
  languages: LanguageOption[];
  language: LanguageKey;
  onLanguage: (next: LanguageKey) => void;
  /** False with no Gemini key — you can still type a message and record it. */
  canDraft: boolean;
  scheme: string;
  maxTouches: number;
  busy: string | null;
  /** Today's cap is used up and no override is on. */
  capReached: boolean;
  onSent: () => void;
  onSkip: () => void;
  /** Writes the message. Only ever from this button — nothing drafts because
   * you arrived at a card. */
  onGenerate: () => void;
  onOutcome: (key: string) => void;
  boxRef: Ref<HTMLTextAreaElement>;
}) {
  const { lead } = item;
  const links = useDeepLinks(lead.place_id, body);

  // config.yaml is hand-edited, so an unknown scheme is possible; web is the
  // one that works without anything installed, so it is what we fall back to.
  const key: LinkScheme = scheme in links ? (scheme as LinkScheme) : "web";
  const primary = links[key];
  // A https link is opened in another tab so the cockpit — the thing holding
  // your queue and the Sent button — is still sitting where you left it.
  // whatsapp:// hands off to the desktop app and would leave a blank tab.
  const newTab = primary.startsWith("http");
  const others = (Object.keys(SCHEME_NAME) as LinkScheme[])
    .filter((k) => k !== key && links[k])
    .map((k) => ({ key: k, href: links[k], name: SCHEME_NAME[k] }));

  // Opening the link is not sending, and this app never claims otherwise. But
  // once you have opened it, ✓ Sent is what you came here to press, so it
  // becomes the loud button at that moment and not before.
  const [opened, setOpened] = useState(false);
  useEffect(() => setOpened(false), [lead.place_id]);

  const drafting = busy === "draft";

  // Send, then realise you needed to send a correction. `queue_items` is
  // PRIMARY KEY (day, place_id), so the day holds one row per lead and
  // re-adding it is refused — but `messages` has no such constraint, and
  // recording a second message is only ever a row in `messages`.
  //
  // Deliberately behind a click, and deliberately here rather than in the
  // Leads drawer: the drawer is read-only because a second place to message
  // someone from is a second place for the cap to be ignored. This one is on
  // the Send page, and the extra message counts against today's cap like any
  // other, because the cap counts messages that left.
  const [again, setAgain] = useState(false);
  useEffect(() => setAgain(false), [lead.place_id]);

  const settled = item.state !== "pending" && !again;
  const [showOutcomes, setShowOutcomes] = useState(false);

  // Nothing has been written for this lead yet, so the button that writes it
  // is the loud one and it says what it does. Once there is something in the
  // box the same button is a second opinion, not the way forward.
  const blank = !body.trim();
  const langName = (key: string | null) =>
    languages.find((l) => l.key === key)?.label ?? key;

  return (
    <article className="rounded-card border border-line bg-surface">
      <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2
                         border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-[17px] leading-snug font-semibold tracking-tight text-ink">
            {lead.name}
          </h2>
          <p className="mt-0.5 truncate text-[12px] text-dim">
            {[lead.area, lead.city, lead.category].filter(Boolean).join(" · ")}
          </p>
        </div>
        <p className="flex shrink-0 items-center gap-1.5">
          <Badge>
            <span className="tabular">
              {item.position} / {total}
            </span>
          </Badge>
          <Badge tone={item.reason === "followup" ? "signal" : "neutral"}>
            {item.reason === "followup"
              ? "follow-up"
              : item.reason === "manual"
                ? "picked by hand"
                : "first contact"}
          </Badge>
          <Badge title={`Message ${item.touch} of at most ${maxTouches}`}>
            <span className="tabular">
              touch {item.touch}/{maxTouches}
            </span>
          </Badge>
          {/* How late, in days — never the bare due date. "10 Aug" read the
              same whether it was due tomorrow or four days ago. */}
          {item.overdue_days ? (
            <Badge
              tone="alarm"
              title="This follow-up was due and hasn't gone out. Ignore it long
                     enough and the lead is written off rather than offered
                     again every morning."
            >
              <span className="tabular">
                {item.overdue_days}d overdue
              </span>
            </Badge>
          ) : null}
          {/* Skipping is a statement about your afternoon. Several in a row
              has stopped being one, and that is worth seeing while you decide
              whether to skip again. */}
          {item.skips >= 3 ? (
            <Badge title={`You have skipped this business ${item.skips} times`}>
              <span className="tabular">skipped {item.skips}×</span>
            </Badge>
          ) : null}
        </p>
      </header>

      <div className="space-y-4 px-4 py-4">
        <Facts item={item} />

        <p className="flex flex-wrap items-center gap-3 font-mono text-[13px]">
          <a
            href={`tel:+91${lead.phone_digits}`}
            className="tabular text-signal underline decoration-dotted underline-offset-4"
          >
            {lead.phone}
          </a>
          {lead.maps_link && (
            <a
              href={lead.maps_link}
              target="_blank"
              rel="noreferrer noopener"
              className="text-[12px] text-dim underline decoration-dotted underline-offset-4
                         hover:text-ink"
            >
              maps
            </a>
          )}
          {lead.website && (
            <a
              href={lead.website}
              target="_blank"
              rel="noreferrer noopener"
              className="max-w-[16rem] truncate text-[12px] text-dim underline
                         decoration-dotted underline-offset-4 hover:text-ink"
            >
              {lead.website}
            </a>
          )}
        </p>

        <div>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            <label htmlFor="send-body" className="eyebrow">
              message
            </label>
            <span className="flex items-center gap-2.5">
              {/* The language the next generate will use. Sits by the box
                  rather than in settings because it is a per-message
                  decision — this owner reads Hindi, that one doesn't. */}
              <label htmlFor="send-language" className="eyebrow">
                language
              </label>
              <Select
                id="send-language"
                value={language}
                disabled={drafting}
                onChange={(e) => onLanguage(e.target.value as LanguageKey)}
                className="h-9 w-auto text-[13px]"
              >
                {languages.map((l) => (
                  <option key={l.key} value={l.key}>
                    {l.label}
                  </option>
                ))}
              </Select>
              <span
                className={cn(
                  "font-mono text-[11px] tabular",
                  body.length > LONG ? "text-signal" : "text-faint",
                )}
                title={
                  body.length > LONG
                    ? `Long for a cold message — ${LONG} characters is about a phone screen.`
                    : undefined
                }
              >
                {body.length} chars
              </span>
            </span>
          </div>
          <Textarea
            id="send-body"
            ref={boxRef}
            rows={8}
            value={body}
            disabled={drafting}
            onChange={(e) => onBody(e.target.value)}
            placeholder={
              drafting
                ? "writing…"
                : canDraft
                  ? "Nothing written yet — press Generate message, or type your own."
                  : "No Gemini key. Type the message yourself and record it."
            }
            aria-describedby="send-shortcuts"
          />
          <p id="send-shortcuts" className="mt-1.5 text-[12px] text-faint">
            Edit freely. What gets recorded is what's in this box when you
            press Sent, not what was generated. Shortcuts work when the box
            isn't focused — press <Key>Esc</Key> to leave it.
            {item.draft?.lang && item.draft.lang !== language && (
              <>
                {" "}
                <span className="text-signal">
                  This draft is in {langName(item.draft.lang)} — generate again
                  for {langName(language)}.
                </span>
              </>
            )}
          </p>
        </div>

        {/* Write, then open, then send, then say so. Four separate acts, in
            that order, and only the last one touches the database. */}
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant={blank ? "primary" : "ghost"}
            onClick={onGenerate}
            disabled={drafting || busy !== null || !canDraft}
            title={
              canDraft
                ? `Write this message in ${langName(language)}`
                : "No Gemini key — set GEMINI_API_KEY in .env"
            }
          >
            {drafting
              ? "writing…"
              : blank
                ? "Generate message"
                : "Regenerate"}{" "}
            <Key>G</Key>
          </Button>

          <a
            href={primary || undefined}
            target={newTab ? "_blank" : undefined}
            rel={newTab ? "noreferrer noopener" : undefined}
            aria-disabled={!primary}
            onClick={() => primary && setOpened(true)}
            title={
              // A dead button that says nothing is a bug report. When there
              // is no link, this says which of the two reasons it is.
              !primary
                ? body.trim()
                  ? "No link yet — this lead has no usable phone number, " +
                    "or the server didn't answer."
                  : "Write a message first."
                : key === "web"
                  ? "Opens web.whatsapp.com in another tab, with this message " +
                    "already typed. Whichever account is linked in this " +
                    "browser is the one that sends — Business included."
                  : undefined
            }
            className={cn(
              "inline-flex min-h-11 items-center justify-center gap-2 rounded-[4px]",
              "border px-4 text-sm transition-colors duration-100",
              primary
                ? "border-line bg-raised text-ink hover:bg-line hover:border-faint"
                : "pointer-events-none border-line bg-raised text-faint opacity-45",
            )}
          >
            {key === "web" ? "Open in WhatsApp Web" : "Open in WhatsApp"}
            {newTab && (
              <span aria-hidden className="text-faint">
                ↗
              </span>
            )}
          </a>

          <Button
            variant={opened ? "primary" : "default"}
            onClick={onSent}
            disabled={settled || capReached || !body.trim() || busy !== null}
            title={
              capReached
                ? "Today's cap is used up. Tick override below to keep going."
                : undefined
            }
          >
            ✓ Sent <Key>S</Key>
          </Button>

          <Button onClick={onSkip} disabled={settled || busy !== null}>
            Skip <Key>K</Key>
          </Button>
        </div>

        {/* The one thing the day/place_id key would otherwise make
            impossible: a correction, or a second message you actually sent.
            Only offered on a row that has already gone out. */}
        {item.state === "sent" && !again && (
          <p className="text-[12px] text-faint">
            Sent.{" "}
            <button
              type="button"
              onClick={() => setAgain(true)}
              className="text-dim underline decoration-dotted underline-offset-4
                         hover:text-ink"
            >
              Log another message to {lead.name}
            </button>{" "}
            if you sent a correction — it goes into the history as a second
            message and counts against today&rsquo;s cap.
          </p>
        )}

        {others.length > 0 && (
          <p className="text-[12px] text-faint">
            {key === "web"
              ? "Opens in another tab, as whichever account is linked in this browser. If the box comes up empty, try "
              : "If that opens WhatsApp with an empty box, try "}
            {others.map((o, i) => (
              <span key={o.key}>
                {i > 0 && " or "}
                <a
                  href={o.href}
                  target={o.href.startsWith("http") ? "_blank" : undefined}
                  rel={
                    o.href.startsWith("http") ? "noreferrer noopener" : undefined
                  }
                  className="text-dim underline decoration-dotted underline-offset-4
                             hover:text-ink"
                >
                  {o.name}
                </a>
              </span>
            ))}{" "}
            — and set <code className="text-dim">link_scheme</code> in
            config.yaml to whichever one works.
          </p>
        )}

        {/* Outcomes are folded away because most leads never get one on the
            day you message them; three of the six are permanent, and a
            permanent button should take two clicks. */}
        <div className="border-t border-line pt-3">
          <Button
            variant="ghost"
            aria-expanded={showOutcomes}
            aria-controls="outcome-panel"
            onClick={() => setShowOutcomes((v) => !v)}
            className="px-1"
          >
            <span aria-hidden className="text-faint">
              {showOutcomes ? "▾" : "▸"}
            </span>
            Outcome
          </Button>

          {showOutcomes && (
            <div id="outcome-panel" className="mt-2 flex flex-wrap gap-1.5">
              {outcomes.map((o) => (
                <Button
                  key={o.key}
                  variant={o.csv === "donotcall" ? "danger" : "default"}
                  disabled={busy !== null}
                  onClick={() => onOutcome(o.key)}
                  title={
                    o.csv
                      ? `Ends this lead and appends ${o.csv}.csv`
                      : o.days
                        ? `Stops the sequence; next contact in ${o.days} days`
                        : "Stops the sequence"
                  }
                >
                  {o.label}
                </Button>
              ))}
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
