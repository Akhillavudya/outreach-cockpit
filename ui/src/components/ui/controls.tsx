import type {
  InputHTMLAttributes,
  ReactNode,
  Ref,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";
import { cn } from "@/lib/utils";

/** A labelled control. The label is the eyebrow, so a form row reads like a
 * column heading on the call sheet rather than like a web form. */
export function Field({
  label,
  hint,
  htmlFor,
  children,
  className,
}: {
  label: string;
  hint?: string;
  htmlFor?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("min-w-0", className)}>
      <label htmlFor={htmlFor} className="eyebrow block">
        {label}
      </label>
      <div className="mt-1.5">{children}</div>
      {hint && <p className="mt-1.5 text-[12px] text-faint">{hint}</p>}
    </div>
  );
}

const CONTROL =
  "h-11 w-full rounded-[4px] border border-line bg-raised px-3 text-sm text-ink shadow-well " +
  "transition duration-150 ease-out hover:border-faint disabled:opacity-45";

export function Select({
  className,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(CONTROL, "pr-8", className)} {...props} />;
}

/**
 * The message box.
 *
 * Not mono: this is prose you are about to send to a person, and it should
 * look on screen roughly the way it will look in WhatsApp. Everything else in
 * this app is a number and is set in mono; this is the exception on purpose.
 */
export function Textarea({
  className,
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement> & {
  ref?: Ref<HTMLTextAreaElement>;
}) {
  return (
    <textarea
      className={cn(
        "w-full resize-y rounded-[4px] border border-line bg-raised px-3 py-2.5 shadow-well",
        "text-[14px] leading-relaxed text-ink transition duration-150 ease-out",
        "hover:border-faint disabled:opacity-45",
        className,
      )}
      {...props}
    />
  );
}

export function NumberInput({
  className,
  ...props
}: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      type="number"
      inputMode="numeric"
      className={cn(CONTROL, "font-mono tabular", className)}
      {...props}
    />
  );
}

/** A checkbox with its label, sized so the whole thing is the tap target. */
export function Check({
  id,
  label,
  hint,
  checked,
  onChange,
  disabled,
}: {
  id: string;
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label
      htmlFor={id}
      className={cn(
        "flex min-h-11 cursor-pointer items-center gap-2.5 rounded-[4px] px-1",
        disabled && "cursor-not-allowed opacity-45",
      )}
    >
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="size-4 shrink-0 accent-[var(--color-signal)]"
      />
      <span className="text-[13px] text-ink">
        {label}
        {hint && <span className="ml-2 text-faint">{hint}</span>}
      </span>
    </label>
  );
}

/**
 * A toggle in a set of toggles - categories, here.
 *
 * A real button with aria-pressed rather than a styled checkbox: the set is
 * long, they are chosen by clicking, and this way each one is reachable by tab
 * and announces its own state.
 */
export function Chip({
  label,
  pressed,
  disabled,
  onClick,
}: {
  label: string;
  pressed: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "inline-flex min-h-11 items-center rounded-[4px] border px-3 text-[13px]",
        "transition duration-150 ease-out active:scale-[0.97]",
        "disabled:pointer-events-none disabled:opacity-40 disabled:active:scale-100",
        pressed
          ? "border-signal/60 bg-signal/12 text-signal"
          : "border-line bg-raised text-dim hover:border-faint hover:text-ink",
      )}
    >
      {/* The mark that means "chosen" is the same brass tick used everywhere
          else, so the page has one vocabulary. */}
      <span
        aria-hidden
        className={cn(
          "mr-2 h-3.5 w-[3px] rounded-[1px]",
          pressed ? "bg-signal" : "bg-line",
        )}
      />
      {label}
    </button>
  );
}
