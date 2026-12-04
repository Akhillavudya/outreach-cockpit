import { useEffect, useId, useMemo, useRef, useState } from "react";
import { cn } from "@/lib/utils";

export type StateOption = { name: string; cities: number };

/**
 * Pick which state you're generating leads in — the step the city picker now
 * waits on.
 *
 * Unlike a city, a state is a closed set: India's 28 states and 8 union
 * territories, from the server so it can't drift from what `add_city`
 * accepts. So this is the same combobox shape as `CityPicker` — type to
 * narrow, arrow keys move the active option, every row is a 44px target —
 * minus the "add a new one" row, because there is no new one to add.
 *
 * The reason this exists at all: India has cities that share a name across
 * states (Aurangabad in Maharashtra and in Bihar), and with more than one
 * person adding cities from the browser that collision gets more likely, not
 * less. Picking a state first is what keeps the city list underneath it
 * short enough to actually scan.
 */
export function StatePicker({
  id,
  value,
  options,
  disabled,
  onPick,
}: {
  id: string;
  value: string;
  options: StateOption[];
  disabled?: boolean;
  onPick: (state: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();

  const shown = open ? text : value;
  const needle = text.trim().toLowerCase();
  const matches = useMemo(
    () =>
      needle
        ? options.filter((o) => o.name.toLowerCase().includes(needle))
        : options,
    [options, needle],
  );

  useEffect(() => setActive(0), [needle, open]);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);

  function choose(index: number) {
    const picked = matches[index];
    if (!picked) return;
    onPick(picked.name);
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
      if (!matches.length) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i + step + matches.length) % matches.length);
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
          open && matches.length ? `${listId}-${active}` : undefined
        }
        disabled={disabled}
        value={shown}
        placeholder="type a state"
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
        {open ? "▴" : "▾"}
      </span>

      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label="states"
          className="absolute z-20 mt-1 max-h-72 w-full overflow-y-auto rounded-[4px]
                     border border-line bg-surface py-1 shadow-[0_18px_40px_-20px_rgba(0,0,0,0.8)]"
        >
          {!matches.length && (
            <li className="px-3 py-2.5 text-[13px] text-faint">
              No state matches. Clear the box to see all {options.length}.
            </li>
          )}

          {matches.map((opt, i) => (
            <li
              key={opt.name}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={opt.name === value}
              onMouseDown={(e) => {
                e.preventDefault();
                choose(i);
              }}
              onMouseEnter={() => setActive(i)}
              className={cn(
                "flex min-h-11 cursor-pointer flex-wrap items-center justify-between",
                "gap-x-3 gap-y-0.5 px-3 py-1.5 text-[13px] transition-colors duration-100",
                i === active ? "bg-raised text-ink" : "text-dim",
              )}
            >
              <span className="flex min-w-0 items-center gap-2">
                <span
                  aria-hidden
                  className={cn(
                    "h-3.5 w-[3px] shrink-0 rounded-[1px]",
                    opt.name === value ? "bg-signal" : "bg-transparent",
                  )}
                />
                <span className="truncate">{opt.name}</span>
              </span>
              <span className="ml-5 whitespace-nowrap font-mono text-[11px] tabular text-faint">
                {opt.cities ? `${opt.cities} ${opt.cities === 1 ? "city" : "cities"}` : "no cities yet"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
