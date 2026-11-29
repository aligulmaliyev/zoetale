import type { HTMLAttributes } from "react";

/** A panel on the studio floor: a surface one step above the page, with a hairline edge. */
export function Card({ className = "", ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={`rounded-card border border-border bg-surface shadow-low ${className}`}
      {...rest}
    />
  );
}
