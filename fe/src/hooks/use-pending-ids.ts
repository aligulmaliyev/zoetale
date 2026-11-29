"use client";

import { useCallback, useState } from "react";

/** Tracks which items (e.g. scenes) have a request in flight, so several can run at once. */
export function usePendingIds() {
  const [ids, setIds] = useState<ReadonlySet<string>>(new Set());

  const run = useCallback(async <T>(id: string, action: () => Promise<T>): Promise<T> => {
    setIds((current) => new Set(current).add(id));
    try {
      return await action();
    } finally {
      setIds((current) => {
        const next = new Set(current);
        next.delete(id);
        return next;
      });
    }
  }, []);

  return { has: (id: string) => ids.has(id), run };
}
