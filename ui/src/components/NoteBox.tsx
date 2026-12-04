import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, ApiError, type LeadNote } from "@/lib/api";
import { when } from "@/lib/format";
import { cn } from "@/lib/utils";

/** The server's limit, said here so the counter can warn before the save is
 * refused rather than after. `cockpit/notes.py` owns the real one. */
const MAX = 2000;

/**
 * The pinned note: whatever you need to know before you dial, in your words.
 *
 * There are two kinds of note on a lead now and this is the one that is not
 * history. A call note is stuck to the dial it was typed on — "rang 3x,
 * shutter down" is true of that Tuesday and no other day, and the thread
 * under the call bar reads like a log because it is one. This is the
 * standing fact: the owner's name, that the listed number reaches the
 * chemist next door, that they only pick up after four. It survives every
 * call, and it is the first thing the drawer shows because it is the thing
 * you read before the phone starts ringing.
 *
 * Reads as prose until you press edit. A textarea sitting permanently open
 * on a panel you opened to read is a panel that looks like a form, and this
 * is the one field on the page whose usual state is "already written".
 *
 * Ctrl/⌘+Enter saves and Escape cancels, because this is typed one-handed
 * with a phone in the other.
 */
export function NoteBox({
  placeId,
  note,
  onSaved,
}: {
  placeId: string;
  note: LeadNote | null;
  /** Called with what the server now holds, so the caller re-reads rather
   * than guessing — a note that failed to save must not leave a panel
   * claiming it did. */
  onSaved: (note: LeadNote | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(note?.body ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  // A note written on another lead must not follow you to this one.
  useEffect(() => {
    setEditing(false);
    setError(null);
    setDraft(note?.body ?? "");
    // Keyed on the lead, not the note: re-syncing on every save would fight
    // with the box while you are still in it.
  }, [placeId]);

  useEffect(() => {
    if (!editing) return;
    const el = box.current;
    if (!el) return;
    el.focus();
    // Caret at the end, not over the text — you opened this to add to it.
    el.setSelectionRange(el.value.length, el.value.length);
  }, [editing]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.notes.save(placeId, draft);
      onSaved(res.note);
      setDraft(res.note?.body ?? "");
      setEditing(false);
    } catch (e) {
      // A 409 here is a sentence about what was wrong with the note — too
      // long, no such lead — and is worth reading rather than swallowing.
      setError(e instanceof ApiError ? e.message : "Couldn't save that note.");
    } finally {
      setBusy(false);
    }
  }

  function cancel() {
    setDraft(note?.body ?? "");
    setEditing(false);
    setError(null);
  }

  const over = draft.trim().length > MAX;
  const changed = draft.trim() !== (note?.body ?? "");
  // Emptying the box is how you rub a note out, so the button has to say so
  // rather than sitting there greyed out reading "save".
  const clearing = Boolean(note) && !draft.trim();

  if (!editing) {
    return (
      <div>
        {note ? (
          <>
            <p className="rounded-[4px] border border-signal/30 bg-signal/5 px-3
                          py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap
                          text-ink">
              {note.body}
            </p>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setEditing(true)}
                className="px-2"
              >
                edit note
              </Button>
              <span className="font-mono text-[11px] tabular text-faint">
                written {when(note.updated_at)}
              </span>
            </p>
          </>
        ) : (
          <>
            <Button size="sm" onClick={() => setEditing(true)}>
              ＋ add a note
            </Button>
            <p className="mt-2 text-[12px] leading-snug text-faint">
              Anything you want in front of you before you dial — the owner's
              name, that the number reaches the shop next door, that they only
              pick up after four. It stays put through every call; the notes
              under the call log below belong to the dial they were typed on.
            </p>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <label htmlFor={`note-${placeId}`} className="sr-only">
        Note about this business
      </label>
      <textarea
        ref={box}
        id={`note-${placeId}`}
        value={draft}
        rows={4}
        maxLength={MAX + 200}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            cancel();
          } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            void save();
          }
        }}
        placeholder="Owner is Rajesh — only picks up after 4pm. Listed number is the chemist next door."
        className="w-full resize-y rounded-[4px] border border-line bg-raised px-3
                   py-2 text-[13px] leading-relaxed text-ink
                   placeholder:text-faint hover:border-faint
                   focus:border-signal focus:outline-none"
      />

      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="primary"
          size="sm"
          disabled={busy || over || (!changed && !clearing)}
          onClick={() => void save()}
        >
          {busy ? "saving…" : clearing ? "clear the note" : "save note"}
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={cancel}>
          cancel
        </Button>
        <span
          className={cn(
            "ml-auto font-mono text-[11px] tabular",
            over ? "text-alarm" : "text-faint",
          )}
        >
          {draft.trim().length}/{MAX}
        </span>
      </div>

      <p className="text-[11px] text-faint">
        {clearing
          ? "Empty — saving now rubs the note out."
          : "⌘/Ctrl + Enter saves, Escape cancels."}
      </p>

      {error && (
        <p role="alert" className="text-[12px] text-alarm [overflow-wrap:anywhere]">
          {error}
        </p>
      )}
    </div>
  );
}
