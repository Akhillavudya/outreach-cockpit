import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        // `sheet` is the light falling down the card face and the lit hairline
        // along its top edge - the thing that makes a card sit ON the page
        // rather than be a hole cut in it. Defined once, in index.css.
        "sheet rounded-card border border-line/70 bg-surface shadow-card",
        className,
      )}
      {...props}
    />
  );
}

/** A ruled header, like the top line of a ledger column. */
export function CardHead({
  title,
  aside,
  className,
}: {
  title: string;
  aside?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex items-center justify-between gap-3 border-b border-line px-4 py-2.5",
        className,
      )}
    >
      <h2 className="eyebrow">{title}</h2>
      {aside}
    </div>
  );
}

export function CardBody({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-4", className)} {...props} />;
}
