"use client";

import type { ReactNode } from "react";

import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";

/**
 * M36: the settings most videos never change (voice provider, resolution, mouths, clip sound,
 * quality mode, budget), folded under one "Advanced" row below the essentials.
 */
export function AdvancedSettings({ hint, children }: { hint: string; children: ReactNode }) {
  const text = useMessages().advancedSettings;
  return (
    <details className="group rounded-card border border-border">
      <summary className="flex cursor-pointer list-none items-center gap-2 rounded-card px-4 py-3 focus-visible:outline-2 focus-visible:outline-focus [&::-webkit-details-marker]:hidden">
        <Icon
          name="chevronRight"
          className="size-3.5 shrink-0 text-muted transition-transform group-open:rotate-90 motion-reduce:transition-none"
        />
        <span className="flex min-w-0 flex-col">
          <span className="text-sm font-medium">{text.title}</span>
          <span className="text-xs text-muted">{hint}</span>
        </span>
      </summary>
      <div className="flex flex-col gap-6 border-t border-border px-4 py-5">{children}</div>
    </details>
  );
}
