"use client";

import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";

/** "1–50 of 120" with Previous / Next, for lists the API pages by `offset`. */
export function Pager({
  offset,
  limit,
  total,
  shown,
  isLoading = false,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  shown: number;
  isLoading?: boolean;
  onChange: (offset: number) => void;
}) {
  const messages = useMessages();
  if (total === 0) {
    return null;
  }
  return (
    <nav
      aria-label={messages.common.pageRange(offset + 1, offset + shown, total)}
      className="flex flex-wrap items-center justify-between gap-2 border-t border-divider px-4 py-3"
    >
      <p className="timecode text-xs text-muted">
        {messages.common.pageRange(offset + 1, offset + shown, total)}
      </p>
      <div className="flex gap-2">
        <Button
          size="sm"
          disabled={offset === 0 || isLoading}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          {messages.common.previous}
        </Button>
        <Button
          size="sm"
          disabled={offset + shown >= total || isLoading}
          onClick={() => onChange(offset + limit)}
        >
          {messages.common.next}
        </Button>
      </div>
    </nav>
  );
}
