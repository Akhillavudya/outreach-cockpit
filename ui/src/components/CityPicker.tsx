import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { Place } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * Pick a city, or type one that isn't on the list yet.
 *
 * A `<select>` can only offer what config.yaml already holds, which made
 * "scrape a city I haven't set up" a trip to a text editor. This is a
 * combobox instead: type to narrow the list, or type a name nothing matches
 * and the last row becomes "Add it".
 *
 * Built by hand rather than with a library because the behaviour is small and
 * the accessibility is not negotiable - it follows the ARIA combobox pattern,
 * so the list is announced, the active option moves with the arrow keys, and
 * every row is a 44px target.
 */
export function CityPicker({
  id,
  value,
  places,
  disabled,
  busy,
  onPick,
  onAdd,
}: {
  id: string;
  value: string;
  places: Place[];
  disabled?: boolean;
  busy?: boolean;
  onPick: (city: string) => void;
  /** Called for a name that isn't on the list. The city is written to
   * config.yaml before it can be scraped, so this is a real write. */
  onAdd: (city: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();

  // While the list is shut the field shows the chosen city; while it is open
  // it shows what you are typing. Two states, one input - which is what makes
  // it read as a picker rather than as a text box that happens to remember.
  const shown = open ? text : value;

  const typed = text.trim();
  const matches = useMemo(() => {
    const needle = typed.toLowerCase();
    if (!needle) return places;
    return places.filter((p) => p.city.toLowerCase().includes(needle));
  }, [places, typed]);

  const exact = places.some(
    (p) => p.city.toLowerCase() === typed.toLowerCase(),
  );
  // The add row is an option in the same list, so one set of arrow keys
  // reaches everything and Enter always means "the highlighted row".
  const addable = Boolean(typed) && !exact;
  const rows = matches.length + (addable ? 1 : 0);

  useEffect(() => {
    setActive(0);
  }, [typed, open]);

  // Clicking away is how you cancel. Escape does it too, but a click outside
  // is what people actually do and leaving the list open over the form
  // would hide the categories underneath it.
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  function choose(index: number) {
    if (addable && index === matches.length) {
      onAdd(typed);
    } else {
      const picked = matches[index];
      if (!picked) return;
      onPick(picked.city);
    }
    setOpen(false);
    setText("");
    input.current?.blur();
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      if (!rows) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i + step + rows) % rows);
      return;
    }
    if (e.key === "Enter") {
      if (!open) return;
      e.preventDefault();
      choose(active);
      return;
    }
    if (e.key === "Escape" && open) {
      e.preventDefault();
      setOpen(false);
      setText("");
    }
  }

  return (
    <div ref={box} className="relative">
      <input
        ref={input}
        id={id}
        type="text"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={
          open && rows ? `${listId}-${active}` : undefined
        }
        disabled={disabled}
        value={shown}
        placeholder="type a city"
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        className={cn(
          "h-11 w-full rounded-[4px] border border-line bg-raised px-3 pr-9 text-sm",
          "text-ink shadow-well transition duration-150 ease-out",
          "hover:border-faint disabled:opacity-45",
        )}
      />
      <span
        aria-hidden
        className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2
                   font-mono text-[11px] text-faint"
      >
        {busy ? "…" : open ? "▴" : "▾"}
      </span>

      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label="cities"
          className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto rounded-[4px]
                     border border-line bg-surface py-1 shadow-[0_18px_40px_-20px_rgba(0,0,0,0.8)]"
        >
          {!rows && (
            <li className="px-3 py-2.5 text-[13px] text-faint">
              No city matches. Clear the box to see all {places.length}.
            </li>
          )}

          {matches.map((place, i) => (
            <li
              key={place.city}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={place.city === value}
              // The row is not a button: inside a listbox the input keeps
              // focus and the list is driven from it. mousedown rather than
              // click, so the choice lands before the blur closes the list.
              onMouseDown={(e) => {
                e.preventDefault();
                choose(i);
              }}
              onMouseEnter={() => setActive(i)}
              className={cn(
                // Wrapping rather than squeezing: the field is 16rem and the
                // count beside a name is easily half of it, which turned
                // Shillong into "Shil…". When both don't fit, the count drops
                // to a second line and the name keeps its width.
                "flex min-h-11 cursor-pointer flex-wrap items-center justify-between",
                "gap-x-3 gap-y-0.5 px-3 py-1.5 text-[13px] transition-colors duration-100",
                i === active ? "bg-raised text-ink" : "text-dim",
              )}
            >
              <span className="flex min-w-0 items-center gap-2">
                {/* The same brass mark the category chips use for "chosen". */}
                <span
                  aria-hidden
                  className={cn(
                    "h-3.5 w-[3px] shrink-0 rounded-[1px]",
                    place.city === value ? "bg-signal" : "bg-transparent",
                  )}
                />
                <span className="truncate">{place.city}</span>
              </span>
              <span className="ml-5 whitespace-nowrap font-mono text-[11px] tabular text-faint">
                {place.localities.length
                  ? `${place.localities.length} localities`
                  : "city-wide"}
                {place.leads > 0 && ` · ${place.leads} leads`}
              </span>
            </li>
          ))}

          {addable && (
            <li
              id={`${listId}-${matches.length}`}
              role="option"
              aria-selected={false}
              onMouseDown={(e) => {
                e.preventDefault();
                choose(matches.length);
              }}
              onMouseEnter={() => setActive(matches.length)}
              className={cn(
                "mt-1 flex min-h-11 cursor-pointer items-center gap-2 border-t border-line",
                "px-3 pt-2 text-[13px]",
                active === matches.length ? "bg-raised" : "",
              )}
            >
              <span aria-hidden className="font-mono text-signal">
                +
              </span>
              <span className="truncate text-signal">Add “{typed}”</span>
              <span className="ml-auto shrink-0 text-[11px] text-faint">
                writes it to config.yaml
              </span>
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
