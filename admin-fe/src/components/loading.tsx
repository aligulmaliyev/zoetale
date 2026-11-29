"use client";

import { Spinner } from "@/components/ui/spinner";
import { useMessages } from "@/i18n/locale-provider";

/** A list or page waiting for its data. */
export function Loading({ label }: { label?: string }) {
  const messages = useMessages();
  return (
    <div role="status" className="flex items-center gap-2 px-4 py-8 text-sm text-muted">
      <Spinner />
      {label ?? messages.common.loading}
    </div>
  );
}
