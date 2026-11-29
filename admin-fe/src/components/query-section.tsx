"use client";

import type { ReactNode } from "react";

import { ErrorState } from "@/components/error-state";
import { Loading } from "@/components/loading";

interface QueryLike<T> {
  data: T | undefined;
  error: Error | null;
  isFetching: boolean;
  refetch: () => unknown;
}

/** M43: a query's three states in one place: the section error card, loading, then the
 * content once the data is there. */
export function QueryBody<T>({
  query,
  children,
}: {
  query: QueryLike<T>;
  children: (data: T) => ReactNode;
}) {
  if (query.error && !query.data) {
    return (
      <div className="p-4">
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={query.error}
            onRetry={() => void query.refetch()}
            isRetrying={query.isFetching}
          />
        </div>
      </div>
    );
  }
  if (!query.data) {
    return <Loading />;
  }
  return <>{children(query.data)}</>;
}

/** A label above a value, the detail lists' cell. */
export function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="slate">{label}</dt>
      <dd className="min-w-0 text-sm break-words">{children}</dd>
    </div>
  );
}
