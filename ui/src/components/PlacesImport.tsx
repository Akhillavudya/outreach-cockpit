import { useId, useRef, useState } from "react";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import { api, type ImportPlan, type ImportRow } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * Load a researched state file — fifty to a hundred cities and a thousand
 * localities, in one go.
 *
 * The city field above this adds one city at a time, which is the right shape
 * for the city you thought of this morning and the wrong one for a state you
 * had researched in a batch. Two hundred clicks is not a worse version of
 * this panel; it is a reason the localities never get added, and a city
 * without localities is a single city-wide search that Google stops feeding
 * at a couple of dozen per category.
 *
 * Preview first, always. A hundred cities is far too many to check after the
 * fact, so the file is planned against the config before anything is written
 * and you approve a count you can read. The preview and the write run the
 * same planner on the server; the write recomputes it inside the file lock,
 * because a preview can be minutes old.
 */

const ACTION: Record<ImportRow["action"], { tone: Tone; label: string }> = {
  // Brass for the new cities — this page's colour for the thing worth your
  // attention, and a new city is the whole reason to load a file.
  add: { tone: "signal", label: "new" },
  extend: { tone: "neutral", label: "more localities" },
  skip: { tone: "neutral", label: "nothing new" },
};

function Summary({ plan }: { plan: ImportPlan }) {
  const t = plan.totals;
  const bits: string[] = [];
  if (t.add) bits.push(`${t.add} new ${t.add === 1 ? "city" : "cities"}`);
  if (t.extend) bits.push(`${t.extend} already listed, with more localities`);
  if (t.localities)
    bits.push(`${t.localities} ${t.localities === 1 ? "locality" : "localities"}`);
  if (t.skip) bits.push(`${t.skip} unchanged`);
  return (
    <p className="text-[13px] text-dim">
      {bits.length ? bits.join(" · ") : "Nothing new in this file."}
    </p>
  );
}

export function PlacesImport({ onImported }: { onImported: () => void }) {
  const [text, setText] = useState("");
  const [name, setName] = useState<string | null>(null);
  const [plan, setPlan] = useState<ImportPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<ImportPlan | null>(null);
  const [pasting, setPasting] = useState(false);
  const [dragging, setDragging] = useState(false);
  const fileId = useId();
  const pasteId = useId();
  const input = useRef<HTMLInputElement>(null);

  function reset() {
    setText("");
    setName(null);
    setPlan(null);
    setError(null);
    setDone(null);
    if (input.current) input.current.value = "";
  }

  /** Read a file and plan it in one step: a preview nobody asked for is a
   * preview that always happens, which is the point. */
  async function check(source: string, label: string | null) {
    setBusy(true);
    setError(null);
    setDone(null);
    setPlan(null);
    setText(source);
    setName(label);
    try {
      const { plan } = await api.places.importFile(source, true);
      setPlan(plan);
    } catch (e) {
      // A 409 is the server refusing in a sentence — not YAML, no `cities:`,
      // five hundred cities in one file. It is the most useful line here.
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function take(file: File) {
    await check(await file.text(), file.name);
  }

  async function apply() {
    setBusy(true);
    setError(null);
    try {
      const { plan } = await api.places.importFile(text, false);
      setDone(plan);
      setPlan(null);
      setText("");
      setName(null);
      if (input.current) input.current.value = "";
      onImported();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const rows = plan?.cities ?? [];
  const worth = plan ? plan.totals.add + plan.totals.localities > 0 : false;

  return (
    <Card>
      <CardHead
        title="import a state"
        aside={
          name ? (
            <span className="max-w-[14rem] truncate font-mono text-[11px] text-faint">
              {name}
            </span>
          ) : undefined
        }
      />
      <CardBody className="space-y-4">
        <p className="text-[13px] text-dim">
          A YAML file holding <code className="font-mono text-signal">cities:</code>,{" "}
          <code className="font-mono text-signal">localities:</code> and{" "}
          <code className="font-mono text-signal">states:</code> — the same three
          blocks <code className="font-mono">config.yaml</code> has. Everything
          else in the file is ignored. You see what it would change before
          anything is written, and a city already on the list keeps the state
          and localities it already has.
        </p>

        {/* The drop zone is a convenience laid over a real file input, not a
            replacement for one: the label below reaches it from the keyboard
            and the picker works with no pointer at all. */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            const file = e.dataTransfer.files?.[0];
            if (file) void take(file);
          }}
          className={cn(
            "flex flex-wrap items-center gap-3 rounded-[4px] border border-dashed",
            "px-3 py-3 transition-colors duration-150",
            dragging ? "border-signal bg-signal/5" : "border-line bg-base/40",
          )}
        >
          <input
            ref={input}
            id={fileId}
            type="file"
            accept=".yaml,.yml,.txt,text/yaml,text/plain"
            disabled={busy}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void take(file);
            }}
            className="sr-only"
          />
          <label
            htmlFor={fileId}
            className={cn(
              "inline-flex h-11 cursor-pointer items-center justify-center gap-2",
              "rounded-[4px] border border-line bg-raised px-4 text-sm text-ink",
              "transition duration-150 ease-out hover:border-faint hover:bg-line",
              busy && "pointer-events-none opacity-45",
            )}
          >
            Choose a file
          </label>
          <span className="text-[12px] text-faint">
            or drop one here
          </span>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPasting((p) => !p)}
            aria-expanded={pasting}
            aria-controls={pasteId}
            className="min-h-11 text-[13px] text-dim underline decoration-dotted
                       underline-offset-4 hover:text-ink
                       disabled:pointer-events-none disabled:opacity-45"
          >
            or paste it
          </button>
        </div>

        {pasting && (
          <div id={pasteId}>
            <label htmlFor={`${pasteId}-box`} className="eyebrow block">
              paste the file
            </label>
            <textarea
              id={`${pasteId}-box`}
              rows={6}
              spellCheck={false}
              disabled={busy}
              defaultValue=""
              onChange={(e) => {
                setPlan(null);
                setText(e.target.value);
                setName(null);
              }}
              placeholder={"cities:\n  - Pune\n\nlocalities:\n  Pune:\n    - Kothrud\n\nstates:\n  Pune: Maharashtra"}
              className={cn(
                "mt-1.5 w-full rounded-[4px] border border-line bg-raised px-3 py-2.5",
                "font-mono text-[12px] text-ink shadow-well",
                "transition duration-150 ease-out hover:border-faint",
                "disabled:opacity-45",
              )}
            />
            <Button
              size="sm"
              className="mt-2"
              disabled={busy || !text.trim()}
              onClick={() => void check(text, null)}
            >
              {busy ? "checking…" : "Check it"}
            </Button>
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="rounded-[4px] border border-alarm/40 bg-alarm/10 px-3 py-2.5
                       text-[13px] text-alarm"
          >
            {error}
          </p>
        )}

        {done && (
          <div className="rounded-[4px] border border-jade/40 bg-jade/10 px-3 py-2.5">
            <p className="text-[13px] text-jade">
              Imported. {done.totals.add}{" "}
              {done.totals.add === 1 ? "city" : "cities"} added,{" "}
              {done.totals.localities}{" "}
              {done.totals.localities === 1 ? "locality" : "localities"} written
              to config.yaml.
            </p>
            <p className="mt-1 text-[12px] text-faint">
              They are in the state picker above now, and{" "}
              <code className="font-mono">run.py --city</code> accepts them this
              second. Pick your categories and start a run, or sweep the whole
              state at once.
            </p>
          </div>
        )}

        {plan && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <Summary plan={plan} />
              <Button size="sm" variant="ghost" onClick={reset} disabled={busy}>
                Cancel
              </Button>
            </div>

            {/* Wider than a phone, so it scrolls inside its own box. */}
            <div className="max-h-96 overflow-auto rounded-[4px] border border-line">
              <table className="w-full min-w-[32rem] border-collapse text-[13px]">
                <thead className="sticky top-0 bg-raised">
                  <tr className="border-b border-line text-left">
                    {["city", "state", "localities", ""].map((h, i) => (
                      <th
                        key={h || i}
                        className={cn(
                          "px-3 py-2 font-mono text-[11px] font-medium",
                          "tracking-[0.09em] text-faint uppercase",
                          i === 2 && "text-right",
                        )}
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr
                      key={row.city}
                      className="border-b border-line/60 last:border-0"
                    >
                      <td className="px-3 py-1.5 text-ink">{row.city}</td>
                      <td className="px-3 py-1.5 text-dim">{row.state}</td>
                      <td
                        className="px-3 py-1.5 text-right font-mono text-[12px] tabular"
                        title={row.add.join(", ") || undefined}
                      >
                        <span className={row.add.length ? "text-ink" : "text-faint"}>
                          {row.add.length ? `+${row.add.length}` : "—"}
                        </span>
                        {row.have > 0 && (
                          <span className="text-faint"> of {row.have + row.add.length}</span>
                        )}
                      </td>
                      <td className="px-3 py-1.5">
                        <Badge tone={ACTION[row.action].tone} title={row.note ?? undefined}>
                          {ACTION[row.action].label}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {plan.rejected.length > 0 && (
              <details className="rounded-[4px] border border-line bg-base/40 px-3 py-2.5">
                <summary className="min-h-11 cursor-pointer text-[13px] text-dim
                                    marker:text-faint">
                  {plan.rejected.length}{" "}
                  {plan.rejected.length === 1 ? "line" : "lines"} this file
                  can&rsquo;t offer — the rest still imports
                </summary>
                <ul className="mt-2 space-y-1.5">
                  {plan.rejected.map((r, i) => (
                    <li key={`${r.name}-${i}`} className="text-[12px] text-faint">
                      <span className="text-dim">{r.name}</span> — {r.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}

            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                disabled={busy || !worth}
                onClick={() => void apply()}
              >
                {busy
                  ? "importing…"
                  : worth
                    ? `Import ${plan.totals.add + plan.totals.extend} ${
                        plan.totals.add + plan.totals.extend === 1
                          ? "city"
                          : "cities"
                      }`
                    : "Nothing to import"}
              </Button>
              <span className="text-[12px] text-faint">
                One edit to config.yaml, with a backup taken first. Your
                comments and every other setting in the file are left alone.
              </span>
            </div>
          </div>
        )}

        {busy && !plan && !error && (
          <p className="text-[13px] text-faint">Reading the file…</p>
        )}
      </CardBody>
    </Card>
  );
}
