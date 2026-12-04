import { useEffect, useRef, useState } from "react";
import type { Run } from "@/lib/api";

/**
 * Follow one run's output over server-sent events.
 *
 * Two details do most of the work here:
 *
 * Every line arrives with its index, and lines are stored by that index rather
 * than appended. EventSource reconnects on its own after a dropped connection
 * and the server replays from the top, so indexing makes a reconnect idempotent
 * instead of doubling the log.
 *
 * The stream is closed explicitly when the run ends. A server that simply stops
 * looks to the browser like a connection failure, and it would reconnect to a
 * finished run every three seconds for as long as the tab stayed open.
 */
export function useRunStream(runId: number | null) {
  const [lines, setLines] = useState<string[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [connected, setConnected] = useState(false);
  /** The run that started the moment this one finished, when a queue was
   * behind it. Named in the end frame so a state sweep can be followed from
   * one city to the next instead of going quiet until someone reloads. */
  const [next, setNext] = useState<number | null>(null);
  const ended = useRef(false);

  useEffect(() => {
    setLines([]);
    setRun(null);
    setConnected(false);
    setNext(null);
    ended.current = false;
    if (runId == null) return;

    const source = new EventSource(`/api/runs/${runId}/stream`);
    // Lines can arrive hundreds at a time when a cached city replays. Batching
    // them into one state update keeps that from becoming hundreds of renders.
    const pending = new Map<number, string>();
    let timer: number | undefined;

    const flush = () => {
      timer = undefined;
      if (!pending.size) return;
      const batch = [...pending];
      pending.clear();
      setLines((prev) => {
        const next = prev.slice();
        for (const [i, text] of batch) next[i] = text;
        return next;
      });
    };

    source.addEventListener("run", (e) => setRun(JSON.parse(e.data)));

    source.addEventListener("line", (e) => {
      const { i, text } = JSON.parse(e.data) as { i: number; text: string };
      pending.set(i, text);
      if (timer === undefined) timer = window.setTimeout(flush, 60);
    });

    // The run row is fetched once, at connect. This is the one field that
    // moves while a run is going.
    source.addEventListener("step", (e) => {
      const { step } = JSON.parse(e.data) as { step: string };
      setRun((prev) => (prev ? { ...prev, step } : prev));
    });

    source.addEventListener("end", (e) => {
      flush();
      const ending = JSON.parse(e.data) as Run & { next?: number | null };
      setRun(ending);
      setNext(ending.next ?? null);
      ended.current = true;
      setConnected(false);
      source.close();
    });

    source.onopen = () => setConnected(true);
    source.onerror = () => {
      setConnected(false);
      // Mid-run this is a blip and EventSource will retry by itself. After the
      // end frame there is nothing to retry for.
      if (ended.current) source.close();
    };

    return () => {
      if (timer !== undefined) clearTimeout(timer);
      source.close();
    };
  }, [runId]);

  return { lines, run, connected, next };
}
