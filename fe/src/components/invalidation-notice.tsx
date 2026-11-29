"use client";

import { Alert } from "@/components/ui/alert";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { InvalidationRead } from "@/lib/api-client";

/** Adds newly reported invalidations to those already shown, without duplicates. */
export function mergeInvalidations(current: InvalidationRead[], added: InvalidationRead[]) {
  const key = (item: InvalidationRead) => `${item.item_type}:${item.item_id}:${item.reason}`;
  const seen = new Set(current.map(key));
  return [...current, ...added.filter((item) => !seen.has(key(item)))];
}

/** One line per item: what it is and why it became stale. */
function describe(item: InvalidationRead, messages: Messages): string {
  return `${messages.invalidations.itemType[item.item_type]}: ${messages.invalidations.reason[item.reason]}`;
}

interface InvalidationNoticeProps {
  invalidations: InvalidationRead[];
  onDismiss: () => void;
}

export function InvalidationNotice({ invalidations, onDismiss }: InvalidationNoticeProps) {
  const messages = useMessages();
  if (invalidations.length === 0) {
    return null;
  }
  return (
    <Alert tone="warning" title={messages.invalidations.title} onDismiss={onDismiss}>
      <ul className="mt-1 list-disc space-y-0.5 pl-5">
        {invalidations.map((item) => (
          <li key={`${item.item_type}-${item.item_id}-${item.reason}`}>
            {describe(item, messages)}
          </li>
        ))}
      </ul>
    </Alert>
  );
}
