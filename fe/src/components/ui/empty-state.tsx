import type { ReactNode } from "react";

import { Zoe } from "@/components/zoe";

/**
 * M36: the one empty state: a dashed card with an optional picture, a title, one line, and
 * the action that fills the page. M45: `hasZoe` puts Zoe there, idle (128 px, 96 on phones),
 * instead of a picture.
 */
export function EmptyState({
  title,
  body,
  action,
  illustration,
  hasZoe = false,
}: {
  title?: string;
  body: ReactNode;
  action?: ReactNode;
  illustration?: ReactNode;
  hasZoe?: boolean;
}) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-card border border-dashed border-border-strong/70 px-6 py-12 text-center">
      {hasZoe ? <Zoe pose="idle" size={128} className="max-sm:size-24!" /> : illustration}
      <div className="flex flex-col items-center gap-1">
        {title && <h3 className="font-display text-base font-semibold">{title}</h3>}
        <p className="max-w-md text-sm text-muted-strong">{body}</p>
      </div>
      {action}
    </div>
  );
}
