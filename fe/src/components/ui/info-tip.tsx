"use client";

import { useId, useState } from "react";

import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";

/**
 * M36: help that used to be a paragraph, as an "i" after a label: the text shows on hover,
 * on focus, or on a click (touch), and is the button's description for screen readers.
 */
export function InfoTip({ text }: { text: string }) {
  const messages = useMessages();
  const tipId = useId();
  const [isPinned, setIsPinned] = useState(false);
  return (
    <span className="group/tip relative inline-flex align-middle">
      <button
        type="button"
        aria-label={messages.common.moreInfo}
        aria-describedby={tipId}
        aria-expanded={isPinned}
        onClick={() => setIsPinned((value) => !value)}
        onBlur={() => setIsPinned(false)}
        className={`inline-flex rounded-pill p-0.5 text-muted hover:text-foreground ${FOCUS_RING}`}
      >
        <Icon name="info" className="size-3.5" />
      </button>
      <span
        id={tipId}
        role="tooltip"
        className={`absolute top-full left-1/2 z-30 mt-1 w-64 -translate-x-1/2 rounded-control border border-border bg-surface-raised px-3 py-2 text-xs font-normal text-muted-strong shadow-mid group-hover/tip:block group-focus-within/tip:block ${
          isPinned ? "block" : "hidden"
        }`}
      >
        {text}
      </span>
    </span>
  );
}
