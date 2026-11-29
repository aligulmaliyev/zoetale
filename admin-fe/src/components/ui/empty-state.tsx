import type { ReactNode } from "react";

/**
 * M36: the one empty state: a dashed card with an optional picture, a title, one line, and
 * the action that fills the page.
 */
export function EmptyState({
  title,
  body,
  action,
  illustration,
}: {
  title?: string;
  body: ReactNode;
  action?: ReactNode;
  illustration?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-card border border-dashed border-border-strong/70 px-6 py-12 text-center">
      {illustration}
      <div className="flex flex-col items-center gap-1">
        {title && <h3 className="font-display text-base font-semibold">{title}</h3>}
        <p className="max-w-md text-sm text-muted-strong">{body}</p>
      </div>
      {action}
    </div>
  );
}
