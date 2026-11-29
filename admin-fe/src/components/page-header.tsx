import type { ReactNode } from "react";

/** A page's title block: the title in the display face, one line on what the page is for,
 * and the page's actions on the right (below at narrow widths). */
export function PageHeader({
  title,
  intro,
  actions,
  eyebrow,
}: {
  title: string;
  intro?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {eyebrow && <div className="mb-2">{eyebrow}</div>}
        <h1 className="font-display text-2xl leading-tight font-semibold tracking-[-0.02em] break-words">
          {title}
        </h1>
        {intro && <p className="mt-1 max-w-3xl text-sm text-muted-strong">{intro}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** A titled card section of a page. */
export function Section({
  title,
  actions,
  children,
  id,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
  id?: string;
}) {
  const headingId = id ? `${id}-heading` : undefined;
  return (
    <section
      aria-labelledby={headingId}
      className="min-w-0 rounded-card border border-border bg-surface shadow-low"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-divider px-4 py-3">
        <h2 id={headingId} className="text-base font-semibold">
          {title}
        </h2>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}
