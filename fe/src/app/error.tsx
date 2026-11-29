"use client";

import { useEffect } from "react";

import { ErrorState } from "@/components/error-state";

/** M41: a page that threw while rendering; the app shell around it keeps working. */
export default function PageError({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return <ErrorState error={error} onRetry={retry} />;
}
