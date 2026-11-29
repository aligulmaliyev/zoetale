"use client";

import { useMessages } from "@/i18n/locale-provider";

interface ApprovalSummaryProps {
  approvedCount: number;
  totalCount: number;
}

export function ApprovalSummary({ approvedCount, totalCount }: ApprovalSummaryProps) {
  const messages = useMessages();
  const percent = totalCount === 0 ? 0 : Math.round((approvedCount / totalCount) * 100);
  const isComplete = totalCount > 0 && approvedCount === totalCount;
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2">
      <p className="text-sm font-medium" aria-live="polite">
        {messages.approval.summary(approvedCount, totalCount)}
      </p>
      <div
        role="progressbar"
        aria-label={messages.approval.summary(approvedCount, totalCount)}
        aria-valuemin={0}
        aria-valuemax={totalCount}
        aria-valuenow={approvedCount}
        className="h-1.5 w-full max-w-xs overflow-hidden rounded-pill bg-border"
      >
        <div
          className={`h-full rounded-pill transition-[width] ${isComplete ? "bg-success" : "bg-accent"}`}
          style={{ width: `${percent}%` }}
        />
      </div>
      {!isComplete && totalCount > 0 && (
        <p className="hidden text-xs text-muted sm:block">{messages.approval.hint}</p>
      )}
    </div>
  );
}
