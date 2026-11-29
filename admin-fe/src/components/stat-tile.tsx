import Link from "next/link";

import { FOCUS_RING } from "@/components/ui/button";

/** One headline number with its label; a link when it leads to the list behind it. */
export function StatTile({
  label,
  value,
  href,
  tone = "default",
}: {
  label: string;
  value: string | number;
  href?: string;
  tone?: "default" | "danger" | "warning";
}) {
  const valueClass =
    tone === "danger" ? "text-danger" : tone === "warning" ? "text-accent" : "text-foreground";
  const body = (
    <>
      <span className="slate">{label}</span>
      <span className={`timecode text-2xl leading-tight font-semibold ${valueClass}`}>{value}</span>
    </>
  );
  const classes =
    "flex min-w-0 flex-col gap-1 rounded-card border border-border bg-surface p-4 shadow-low";
  if (href) {
    return (
      <Link
        href={href}
        className={`${classes} transition-colors hover:border-border-strong ${FOCUS_RING}`}
      >
        {body}
      </Link>
    );
  }
  return <div className={classes}>{body}</div>;
}
