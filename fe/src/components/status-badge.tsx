"use client";

import { Badge, type BadgeTone } from "@/components/ui/badge";
import { useMessages } from "@/i18n/locale-provider";
import type { ContentStatus } from "@/lib/api-client";

const STATUS_TONES: Record<ContentStatus, BadgeTone> = {
  draft: "neutral",
  generating: "info",
  pending_approval: "warning",
  approved: "success",
  failed: "danger",
};

/** A tally light and its label: blinking while a job works on it, steady otherwise. */
export function StatusBadge({ status }: { status: ContentStatus }) {
  const messages = useMessages();
  return (
    <Badge tone={STATUS_TONES[status]}>
      <span
        aria-hidden="true"
        className={`size-1.5 rounded-pill bg-current ${
          status === "generating" ? "motion-safe:animate-tally" : ""
        } ${status === "pending_approval" ? "shadow-[0_0_0_3px] shadow-accent/25" : ""}`}
      />
      {messages.status[status]}
    </Badge>
  );
}
