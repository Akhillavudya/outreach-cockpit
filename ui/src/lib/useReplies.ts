/**
 * The reply inbox, and the two things you can do with a pasted reply.
 *
 * `read` proposes a label and writes nothing. `log` is the only call here
 * that changes anything, and it sends the label you confirmed — never the
 * one the model proposed, unless you left it there. Like `useQueue`, every
 * write re-reads from the server afterwards, so the page shows what the
 * database says rather than what it hoped would happen.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type Classification,
  type Inbox,
  type ReplyResult,
} from "@/lib/api";

export type RepliesState = {
  inbox: Inbox | null;
  loading: boolean;
  error: string | null;
  /** A slow call is in flight: `read` or `log`. */
  busy: string | null;
  load: () => Promise<void>;
  read: (text: string) => Promise<Classification | null>;
  log: (
    placeId: string,
    text: string,
    label: string | null,
  ) => Promise<ReplyResult | null>;
};

export function useReplies(onChange?: () => void): RepliesState {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // The header strip reads today's progress from /api/meta, and logging a
  // reply can take a lead off today's queue. Held in a ref so the callbacks
  // below don't get rebuilt on every render.
  const notify = useRef(onChange);
  notify.current = onChange;

  const load = useCallback(async () => {
    try {
      setInbox(await api.replies.inbox());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const read = useCallback(async (text: string) => {
    setBusy("read");
    setError(null);
    try {
      return await api.replies.classify(text);
    } catch (e) {
      // No key, or a 429 from the free tier. Neither stops you logging the
      // reply yourself, so this is a note rather than a dead end.
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(null);
    }
  }, []);

  const log = useCallback(
    async (placeId: string, text: string, label: string | null) => {
      setBusy("log");
      setError(null);
      try {
        const result = await api.leads.reply(placeId, text, label);
        setInbox(await api.replies.inbox());
        notify.current?.();
        return result;
      } catch (e) {
        setError((e as Error).message);
        await load();
        return null;
      } finally {
        setBusy(null);
      }
    },
    [load],
  );

  return { inbox, loading, error, busy, load, read, log };
}
