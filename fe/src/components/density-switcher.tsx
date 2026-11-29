"use client";

import { useDensity } from "@/components/density-provider";
import { FOCUS_RING } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import { DENSITIES } from "@/lib/density";

/** Compact / Comfortable; the current one is pressed. */
export function DensitySwitcher({ className = "" }: { className?: string }) {
  const { density, setDensity } = useDensity();
  const messages = useMessages();
  return (
    <div
      role="group"
      aria-label={messages.density.label}
      className={`inline-flex shrink-0 rounded-control border border-border-strong p-0.5 ${className}`}
    >
      {DENSITIES.map((option) => {
        const isCurrent = option === density;
        return (
          <button
            key={option}
            type="button"
            aria-pressed={isCurrent}
            onClick={() => setDensity(option)}
            className={`h-6 rounded-[4px] px-2 text-xs font-medium ${FOCUS_RING} ${
              isCurrent
                ? "bg-surface-raised text-foreground"
                : "text-muted hover:bg-surface-subtle hover:text-foreground"
            }`}
          >
            {messages.density[option]}
          </button>
        );
      })}
    </div>
  );
}
