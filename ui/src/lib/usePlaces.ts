/**
 * The city list, each city's state, and each city's localities, as
 * config.yaml holds them.
 *
 * Every action takes the list from its own reply rather than patching the
 * copy in memory. That reply is read off disk after the write, so what the
 * page shows is what the file now says - which matters more here than
 * anywhere else in the app, because the next scrape reads that same file.
 */

import { useCallback, useEffect, useState } from "react";
import { api, type Place, type PlaceList } from "@/lib/api";

export type PlacesState = {
  places: Place[] | null;
  /** India's states and union territories - the fixed set the state picker
   * offers, from the server so it can't drift from what add_city accepts. */
  states: string[];
  error: string | null;
  loading: boolean;
  /** A write is in flight. One at a time - the server splices one edit at a
   * time and two buttons pressed together would race for the file. */
  busy: boolean;
  /** What the last add reported: which names landed, which were already
   * there. Cleared by the next action. */
  skipped: string[];
  /** Localities Gemini suggested for the city just added, and which of them
   * actually landed. Cleared by the next action. */
  suggested: string[];
  reload: () => Promise<void>;
  dismiss: () => void;
  addCity: (city: string, state: string) => Promise<boolean>;
  removeCity: (city: string) => Promise<boolean>;
  setState: (city: string, state: string) => Promise<boolean>;
  addLocalities: (city: string, names: string[]) => Promise<boolean>;
  removeLocality: (city: string, name: string) => Promise<boolean>;
};

export function usePlaces(onChange?: () => void): PlacesState {
  const [places, setPlaces] = useState<Place[] | null>(null);
  const [states, setStates] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<string[]>([]);

  const reload = useCallback(async () => {
    try {
      const { cities, states } = await api.places.list();
      setPlaces(cities);
      setStates(states);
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

  /** Run one write, then take the list from its reply. A 409 is the server
   * refusing in a sentence - a duplicate, a name with a character that can't
   * go into a search query - and the file is untouched when it happens. */
  const run = useCallback(
    async (
      action: () => Promise<PlaceList & { skipped?: string[]; suggested?: string[] }>,
    ) => {
      setBusy(true);
      setError(null);
      setSkipped([]);
      setSuggested([]);
      try {
        const result = await action();
        setPlaces(result.cities);
        setStates(result.states);
        if (result.skipped?.length) setSkipped(result.skipped);
        if (result.suggested?.length) setSuggested(result.suggested);
        onChange?.();
        return true;
      } catch (e) {
        setError((e as Error).message);
        // A refusal changes nothing, but a failure partway through might
        // have. Re-read rather than assume which one this was.
        await reload();
        return false;
      } finally {
        setBusy(false);
      }
    },
    [reload, onChange],
  );

  return {
    places,
    states,
    error,
    loading,
    busy,
    skipped,
    suggested,
    reload,
    dismiss: useCallback(() => {
      setError(null);
      setSkipped([]);
      setSuggested([]);
    }, []),
    addCity: useCallback(
      (city: string, state: string) => run(() => api.places.addCity(city, state)),
      [run],
    ),
    removeCity: useCallback(
      (city: string) => run(() => api.places.removeCity(city)),
      [run],
    ),
    setState: useCallback(
      (city: string, state: string) => run(() => api.places.setState(city, state)),
      [run],
    ),
    addLocalities: useCallback(
      (city: string, names: string[]) =>
        run(() => api.places.addLocalities(city, names)),
      [run],
    ),
    removeLocality: useCallback(
      (city: string, name: string) =>
        run(() => api.places.removeLocality(city, name)),
      [run],
    ),
  };
}
