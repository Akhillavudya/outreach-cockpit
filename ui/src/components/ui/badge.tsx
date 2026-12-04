import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export type Tone = "neutral" | "signal" | "jade" | "alarm";

const TONES: Record<Tone, string> = {
  neutral: "border-line bg-raised text-dim",
  signal: "border-signal/40 bg-signal/10 text-signal",
  jade: "border-jade/40 bg-jade/10 text-jade",
  alarm: "border-alarm/40 bg-alarm/10 text-alarm",
};

export function Badge({
  children,
  tone = "neutral",
  className,
  title,
}: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
  /** The unabbreviated value, for a badge whose label had to be shortened. */
  title?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-[3px] border px-1.5 py-0.5",
        "font-mono text-[11px] leading-5 whitespace-nowrap",
        TONES[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}
