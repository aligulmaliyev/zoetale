"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { addQueuedJobs } from "@/hooks/use-project";
import { createShort, deleteShort, listShorts, type ShortCreate } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

const POLL_INTERVAL_MS = 2000;

/** The project's shorts, polled while one is being made. */
export function useShorts(projectId: string, { enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: queryKeys.shorts(projectId),
    queryFn: () => listShorts(projectId),
    enabled,
    refetchInterval: (query) =>
      query.state.data?.some((short) => short.status === "generating") ? POLL_INTERVAL_MS : false,
  });
}

export function useCreateShort(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: ShortCreate) => createShort(projectId, body),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return queryClient.invalidateQueries({ queryKey: queryKeys.shorts(projectId) });
    },
  });
}

export function useDeleteShort(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (shortId: string) => deleteShort(shortId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.shorts(projectId) }),
  });
}
