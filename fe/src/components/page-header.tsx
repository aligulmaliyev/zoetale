import type { ReactNode } from "react";

interface PageHeaderProps {
  /** The slate above the title ("WORKSPACE"). */
  eyebrow?: string;
  title: string;
  intro?: string;
  /** Page-wide actions, shown at the end of the header. */
  actions?: ReactNode;
}

/** The title block of a top-level page, set like a title card. */
export function PageHeader({ eyebrow, title, intro, actions }: PageHeaderProps) {
  return (
    <header className="flex flex-col gap-5 border-b border-border pb-8 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex max-w-3xl min-w-0 flex-col gap-3">
        {eyebrow && <p className="slate text-muted">{eyebrow}</p>}
        <h1 className="font-display text-3xl leading-[1.1] font-semibold tracking-[-0.02em] break-words sm:text-4xl">
          {title}
        </h1>
        {intro && <p className="max-w-2xl text-base leading-7 text-muted-strong">{intro}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** The page column every top-level page sits in: wide for lists, narrow for forms. */
export function pageClasses(width: "wide" | "narrow" = "wide"): string {
  return `mx-auto flex w-full ${width === "wide" ? "max-w-[1400px]" : "max-w-4xl gap-8"} flex-1 flex-col px-4 py-8 focus:outline-none sm:px-6 sm:py-10 lg:px-10`;
}
