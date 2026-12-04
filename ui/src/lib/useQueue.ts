/**
 * Today's list, and the four things you can do to a lead on it.
 *
 * Every action here re-reads the queue from the server afterwards rather than
 * patching the copy in memory. That costs one local request and buys the
 * property phase D is judged on: what the page shows is what the database
 * says, not what the page believed would happen.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type LanguageKey, type Queue } from "@/lib/api";

export type QueueState = {
  queue: Queue | null;
  error: string | null;
  loading: boolean;
  /** A slow action is in flight — `sent`, `skip`, `draft`… */
  busy: string | null;
  load: () => Promise<void>;
  build: () => Promise<void>;
  clear: () => Promise<void>;
  /** Take one lead back off today's list. Putting one on is the Leads
   * page's button, not this page's. */
  remove: (placeId: string) => Promise<boolean>;
  draft: (placeId: string, language?: LanguageKey) => Promise<string | null>;
  draftAhead: (limit?: number, language?: LanguageKey) => Promise<void>;
  /** `correction` records a second message to a business already messaged
   * today without consuming a touch — see `api.leads.sent`. */
  send: (placeId: string, body: string, correction?: boolean) => Promise<boolean>;
  skip: (placeId: string) => Promise<boolean>;
  outcome: (placeId: string, key: string) => Promise<boolean>;
};

export function useQueue(onChange?: () => void): QueueState {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);

  // The header strip reads today's progress from /api/meta, so anything that
  // changes the queue has to tell it. Held in a ref so `run` doesn't need it
  // in its dependency list and re-create every callback below on each render.
  const notify = useRef(onChange);
  notify.current = onChange;

  const load = useCallback(async () => {
    try {
      setQueue(await api.queue.today());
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

  /** Run one action, then re-read. Returns false if it was refused, with the
   * refusal left in `error` — a 409 here is a sentence worth reading. */
  const run = useCallback(
    async (label: string, action: () => Promise<unknown>) => {
      setBusy(label);
      setError(null);
      try {
        await action();
        setQueue(await api.queue.today());
        notify.current?.();
        return true;
      } catch (e) {
        const err = e as ApiError;
        setError(err.message);
        // A refusal still changes nothing, but a failure halfway through an
        // action might have; re-read either way rather than guess.
        await load();
        return false;
      } finally {
        setBusy(null);
      }
    },
    [load],
  );

  const draft = useCallback(async (placeId: string, language?: LanguageKey) => {
    setBusy("draft");
    setError(null);
    try {
      const { message } = await api.leads.draft(placeId, language);
      // Only the one draft changed, so re-read to keep the item's `draft`
      // field honest, but hand the body straight back so the box fills
      // without waiting for the round trip.
      void api.queue.today().then(setQueue);
      return message;
    } catch (e) {
      setError((e as Error).message);
      return null;
    } finally {
      setBusy(null);
    }
  }, []);

  return {
    queue,
    error,
    loading,
    busy,
    load,
    build: useCallback(
      () => run("build", api.queue.build).then(() => undefined),
      [run],
    ),
    clear: useCallback(
      () => run("clear", api.queue.clear).then(() => undefined),
      [run],
    ),
    remove: useCallback(
      (placeId: string) => run("remove", () => api.queue.remove(placeId)),
      [run],
    ),
    draft,
    draftAhead: useCallback(
      (limit = 5, language?: LanguageKey) =>
        run("draftAhead", () => api.queue.drafts(limit, language)).then(
          () => undefined,
        ),
      [run],
    ),
    send: useCallback(
      (placeId: string, body: string, correction = false) =>
        run("sent", () => api.leads.sent(placeId, body, correction)),
      [run],
    ),
    skip: useCallback(
      (placeId: string) => run("skip", () => api.leads.skip(placeId)),
      [run],
    ),
    outcome: useCallback(
      (placeId: string, key: string) =>
        run("outcome", () => api.leads.outcome(placeId, key)),
      [run],
    ),
  };
}
