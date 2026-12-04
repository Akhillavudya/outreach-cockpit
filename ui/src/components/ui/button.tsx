import type { ButtonHTMLAttributes, Ref } from "react";
import { cn } from "@/lib/utils";

type Variant = "default" | "primary" | "ghost" | "danger";
type Size = "sm" | "md";

const VARIANTS: Record<Variant, string> = {
  default:
    "bg-raised text-ink border-line hover:bg-line hover:border-faint",
  // The brass glow is a token now, because brass is a different hex in light
  // mode and a hardcoded rgba() would have kept throwing a dark-theme shadow
  // onto a paper page.
  primary:
    "bg-signal text-signal-ink border-signal hover:bg-signal/90 font-semibold " +
    "shadow-signal",
  ghost: "bg-transparent text-dim border-transparent hover:text-ink hover:bg-raised",
  danger: "bg-transparent text-alarm border-alarm/40 hover:bg-alarm/10",
};

// 44px is the floor for anything you tap; sm is for controls that sit inside
// a dense row where a full-height button would break the line.
const SIZES: Record<Size, string> = {
  sm: "h-9 px-3 text-[13px]",
  md: "h-11 px-4 text-sm",
};

export function Button({
  className,
  variant = "default",
  size = "md",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  // React 19 passes `ref` to a function component as an ordinary prop; the
  // type just has to say so. The drawer needs it to move focus on open.
  ref?: Ref<HTMLButtonElement>;
}) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-[4px] border",
        "transition duration-150 ease-out active:scale-[0.97]",
        "disabled:pointer-events-none disabled:opacity-45 disabled:active:scale-100",
        VARIANTS[variant],
        SIZES[size],
        className,
      )}
      {...props}
    />
  );
}
