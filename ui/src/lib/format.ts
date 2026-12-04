/**
 * Dates and durations, formatted the way a log is read.
 *
 * The backend writes local ISO timestamps with no zone suffix, which is what
 * `datetime.now().isoformat()` produces and what `new Date()` parses as local
 * time. Server and browser are the same machine here, so that is right rather
 * than merely convenient.
 */

function clock(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Time of day, or the date too once it isn't today. */
export function when(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? clock(iso)
    : `${d.toLocaleDateString([], { day: "2-digit", month: "short" })} ${clock(iso)}`;
}

/** mm:ss, or h:mm:ss once a run has been going long enough to need it. */
export function elapsed(fromIso: string, toIso?: string | null): string {
  const from = new Date(fromIso).getTime();
  const to = toIso ? new Date(toIso).getTime() : Date.now();
  const secs = Math.max(0, Math.round((to - from) / 1000));
  const mm = Math.floor(secs / 60) % 60;
  const ss = secs % 60;
  const hh = Math.floor(secs / 3600);
  const pad = (n: number) => String(n).padStart(2, "0");
  return hh ? `${hh}:${pad(mm)}:${pad(ss)}` : `${pad(mm)}:${pad(ss)}`;
}
