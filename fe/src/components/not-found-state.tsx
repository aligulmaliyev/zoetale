"use client";

import { ErrorState } from "@/components/error-state";
import { useMessages } from "@/i18n/locale-provider";

/** The page-level "not found" card (no error object: Next.js's `not-found` page). */
export function NotFoundState() {
  const { title, body } = useMessages().errorStates.kinds.not_found;
  return (
    <ErrorState
      error={null}
      described={{
        kind: "not_found",
        title,
        body,
        actions: ["home"],
        requestId: null,
        retriesByItself: false,
        retryAfterSeconds: null,
        serverText: null,
        debug: null,
      }}
    />
  );
}
