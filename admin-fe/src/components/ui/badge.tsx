import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "info" | "warning" | "success" | "danger" | "accent";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-surface-subtle text-muted-strong ring-border-strong/60",
  info: "bg-info-surface text-info-strong ring-info/25",
  warning: "bg-accent-surface text-accent-strong ring-accent/30",
  success: "bg-success-surface text-success-strong ring-success/25",
  danger: "bg-danger-surface text-danger-strong ring-danger/25",
  accent: "bg-accent-surface text-accent-strong ring-accent/30",
};

export function Badge({ tone, children }: { tone: BadgeTone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex min-h-6 items-center gap-2 rounded-pill px-3 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${TONE_CLASSES[tone]}`}
    >
      {children}
    </span>
  );
}
