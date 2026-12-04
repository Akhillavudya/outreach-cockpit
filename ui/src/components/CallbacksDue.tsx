import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CallBar } from "@/components/CallBar";
import { Card, CardBody, CardHead } from "@/components/ui/card";
import { api, type Lead } from "@/lib/api";
import { callbackLabel, callsOf } from "@/lib/calls";
import { cn } from "@/lib/utils";

/**
 * The callbacks you promised, soonest first.
 *
 * A callback is the only thing in this application that somebody else is
 * expecting, so it gets a panel of its own rather than being a filter you
 * have to remember to apply. It carries the call bar, because the whole
 * transaction is "ring the top one, press what happened, it leaves the list".
 *
 * Due means the date is today or earlier. The time on a callback is what you
 * said, not a lock: a 3pm callback looked at at 4pm is the one you want at
 * the top of the page, not one that has failed.
 */
export function CallbacksDue() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [booked, setBooked] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    api.calls
      .due()
      .then((d) => {
        setLeads(d.leads);
        setBooked(d.callbacks.booked);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(reload, [reload]);

  const later = Math.max(0, booked - leads.length);

  return (
    <Card>
      <CardHead
        title="callbacks due"
        aside={
          <span className="font-mono text-[11px] tabular text-faint">
            {leads.length} due{later ? ` · ${later} later` : ""}
          </span>
        }
      />
      {error ? (
        <CardBody>
          <p role="alert" className="text-[13px] text-alarm">
            {error}
          </p>
        </CardBody>
      ) : leads.length === 0 ? (
        <CardBody>
          <p className="text-[13px] text-faint">
            {booked
              ? `Nothing due yet — ${booked} callback${booked === 1 ? "" : "s"} booked for later.`
              : "No callbacks booked. Press ↻ on a lead after a call to put one here."}
          </p>
        </CardBody>
      ) : (
        <ul>
          {leads.map((lead) => {
            const back = callbackLabel(callsOf(lead).callback_at);
            return (
              <li
                key={lead.place_id}
                className="border-b border-line px-4 py-3 last:border-b-0"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <Link
                    to={`/leads/${encodeURIComponent(lead.city)}?lead=${encodeURIComponent(lead.place_id)}`}
                    className="min-w-0 flex-1 truncate text-[14px] text-ink
                               hover:text-signal"
                  >
                    {lead.name}
                  </Link>
                  <span
                    className={cn(
                      "font-mono text-[12px] tabular",
                      back.late ? "text-alarm" : "text-signal",
                    )}
                  >
                    ↻ {back.text}
                    {back.late ? ` +${back.late}d` : ""}
                  </span>
                </div>
                <p className="mt-0.5 flex flex-wrap items-center gap-x-3 text-[12px] text-dim">
                  <span className="truncate">
                    {[lead.area, lead.city].filter(Boolean).join(" · ")}
                  </span>
                  {lead.phone && (
                    <a
                      href={`tel:+91${lead.phone_digits}`}
                      className="font-mono tabular text-signal underline
                                 decoration-dotted underline-offset-4"
                    >
                      {lead.phone}
                    </a>
                  )}
                  {callsOf(lead).note && (
                    <span className="min-w-0 truncate text-faint">
                      “{callsOf(lead).note}”
                    </span>
                  )}
                </p>
                {/* The pinned note, above the buttons rather than below
                    them: "ring after 4pm" is worth nothing underneath the
                    button you already pressed at eleven. Brass, because on
                    a card telling you to ring someone now it is by
                    definition the thing worth reading first. */}
                {lead.note && (
                  <p
                    className="mt-1.5 flex items-start gap-1.5 text-[12px]
                               leading-snug text-signal"
                    title={lead.note.body}
                  >
                    <span aria-hidden className="shrink-0">
                      ✎
                    </span>
                    <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">
                      <span className="sr-only">Note: </span>
                      {lead.note.body}
                    </span>
                  </p>
                )}
                <div className="mt-2">
                  <CallBar lead={lead} dense onChanged={reload} />
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
