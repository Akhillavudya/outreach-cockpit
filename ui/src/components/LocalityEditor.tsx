import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import type { Place } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * The localities `run.py` will sweep inside one city.
 *
 * This is the setting that decides how many businesses a scrape can find. A
 * city-wide search runs dry at a couple of dozen per category because that is
 * where Google stops feeding it; the same city asked locality by locality
 * keeps going. So the panel says which of the two a city is set up for, in
 * words, rather than showing an empty list and letting you assume it's fine.
 *
 * Adds are batched: type or paste "Kothrud, Baner, Viman Nagar" and it is one
 * request and one edit to config.yaml.
 */
export function LocalityEditor({
  place,
  disabled,
  busy,
  onAdd,
  onRemove,
  onRemoveCity,
}: {
  place: Place;
  disabled?: boolean;
  busy?: boolean;
  onAdd: (names: string[]) => void;
  onRemove: (name: string) => void;
  onRemoveCity: () => void;
}) {
  const [text, setText] = useState("");
  const [confirming, setConfirming] = useState(false);
  const inputId = useId();

  // A different city is a different question; an armed "remove" button must
  // not survive the switch and delete the one you moved to.
  useEffect(() => {
    setConfirming(false);
    setText("");
  }, [place.city]);

  // Commas and newlines both, because a list of localities gets pasted at
  // least as often as it gets typed.
  const names = text
    .split(/[,\n]/)
    .map((n) => n.trim())
    .filter(Boolean);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!names.length) return;
    onAdd(names);
    setText("");
  }

  return (
    <div className="rounded-[4px] border border-line bg-base/40">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-3 py-2.5">
        <p className="text-[13px] text-dim">
          {place.localities.length ? (
            <>
              <span className="font-mono tabular text-ink">
                {place.localities.length}
              </span>{" "}
              localities — one Google search each, then merged on the place id.
            </>
          ) : (
            <>
              No localities. {place.city} gets{" "}
              <span className="text-signal">one city-wide search</span>, which
              Google stops feeding at a couple of dozen per category.
            </>
          )}
        </p>
        {place.leads > 0 && (
          <span className="font-mono text-[11px] tabular text-faint">
            {place.leads} leads scraped
          </span>
        )}
      </div>

      {place.localities.length > 0 && (
        <ul className="flex flex-wrap gap-1.5 border-t border-line px-3 py-3">
          {place.localities.map((name) => (
            <li
              key={name}
              className="flex items-center overflow-hidden rounded-[4px] border
                         border-line bg-raised"
            >
              <span className="py-2.5 pl-3 pr-1.5 text-[13px] text-dim">
                {name}
              </span>
              <button
                type="button"
                disabled={disabled || busy}
                onClick={() => onRemove(name)}
                aria-label={`Remove ${name} from ${place.city}`}
                title={`Remove ${name}`}
                className="flex h-11 w-11 items-center justify-center text-faint
                           transition-colors duration-150 hover:bg-alarm/10
                           hover:text-alarm disabled:pointer-events-none
                           disabled:opacity-45"
              >
                <span aria-hidden>×</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      <form
        onSubmit={submit}
        className="flex flex-wrap items-end gap-2 border-t border-line px-3 py-3"
      >
        <div className="min-w-0 flex-1">
          <label htmlFor={inputId} className="eyebrow block">
            add localities to {place.city}
          </label>
          <input
            id={inputId}
            type="text"
            autoComplete="off"
            spellCheck={false}
            disabled={disabled || busy}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Kothrud, Baner, Viman Nagar"
            className={cn(
              "mt-1.5 h-11 w-full rounded-[4px] border border-line bg-raised px-3",
              "text-sm text-ink shadow-well transition duration-150 ease-out",
              "hover:border-faint disabled:opacity-45",
            )}
          />
        </div>
        <Button type="submit" disabled={disabled || busy || !names.length}>
          {names.length > 1 ? `Add ${names.length}` : "Add"}
        </Button>
      </form>

      <div className="flex flex-wrap items-center gap-3 border-t border-line px-3 py-2.5">
        {confirming ? (
          <>
            <Button
              size="sm"
              variant="danger"
              disabled={disabled || busy}
              onClick={() => {
                onRemoveCity();
                setConfirming(false);
              }}
            >
              Yes, take {place.city} off the list
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep it
            </Button>
            <p className="text-[12px] text-faint">
              {place.leads > 0
                ? `Its ${place.leads} leads stay in the database — this only stops it being offered here.`
                : "It goes out of config.yaml. Nothing else changes."}
            </p>
          </>
        ) : (
          <Button
            size="sm"
            variant="ghost"
            disabled={disabled || busy}
            onClick={() => setConfirming(true)}
          >
            Remove {place.city}
          </Button>
        )}
      </div>
    </div>
  );
}
