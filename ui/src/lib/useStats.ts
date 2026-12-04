/**
 * The dashboard's numbers, and the workbook rebuild button.
 *
 * One request for the whole page, because every tile on it is a fact about
 * the same moment. `rebuild` is the exception to this file being read-only —
 * it starts `run.py --city X --rebuild-only` and then watches it, because a
 * button that says "started" and never says "finished" is a button you press
 * twice.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Run, type Stats } from "@/lib/api";

/** How often a running rebuild is re-read. It takes seconds, not minutes, and
 * this is a cheap SELECT against a row the runner already updated. */
const POLL_MS = 1000;

/** Where a city's rebuild has got to. `null` for a city nobody pressed. */
export type Rebuild = {
  city: string;
  run: Run | null;
  /** Set when the preflight refused it — another run going, or the workbook
   * open in Excel. A sentence, not a code. */
  error: string | null;
  done: boolean;
};

export type StatsState = {
  stats: Stats | null;
  loading: boolean;
  error: string | null;
  reload: () => Promise<void>;
  /** Per city, so two cards can't share one spinner. */
  rebuilds: Record<string, Rebuild>;
  rebuild: (city: string) => Promise<void>;
};

export function useStats(): StatsState {
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [rebuilds, setRebuilds] = useState<Record<string, Rebuild>>({});

  // Every timer this hook started, so unmounting the page stops all of them
  // rather than leaving a poll running against a component that is gone.
  const timers = useRef<number[]>([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const reload = useCallback(async () => {
    try {
      setStats(await api.stats());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const rebuild = useCallback(
    async (city: string) => {
      setRebuilds((r) => ({
        ...r,
        [city]: { city, run: null, error: null, done: false },
      }));

      let run: Run;
      try {
        run = await api.excel.rebuild(city);
      } catch (e) {
        setRebuilds((r) => ({
          ...r,
          [city]: { city, run: null, error: (e as Error).message, done: true },
        }));
        return;
      }
      setRebuilds((r) => ({ ...r, [city]: { city, run, error: null, done: false } }));

      const poll = async () => {
        let latest: Run;
        try {
          latest = await api.runs.one(run.id);
        } catch {
          // A rebuild that finished while the network hiccuped is still a
          // rebuild that finished; stop watching rather than spin.
          setRebuilds((r) => ({ ...r, [city]: { ...r[city], done: true } }));
          return;
        }
        const done = latest.status !== "running";
        setRebuilds((r) => ({
          ...r,
          [city]: { city, run: latest, error: null, done },
        }));
        if (done) {
          // The run may have re-read the CSVs and dropped leads off the call
          // list, so the counts on this page can have moved.
          void reload();
          return;
        }
        timers.current.push(window.setTimeout(() => void poll(), POLL_MS));
      };
      timers.current.push(window.setTimeout(() => void poll(), POLL_MS));
    },
    [reload],
  );

  return { stats, loading, error, reload, rebuilds, rebuild };
}
