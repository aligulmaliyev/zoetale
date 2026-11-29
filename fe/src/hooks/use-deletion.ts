"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import {
  deleteItems,
  deletePublishKit,
  deleteThumbnails,
  deleteVoiceSamples,
  getCleanup,
  getVoiceSamples,
  previewDeletion,
  runCleanup,
  type CleanupRef,
  type DeletionRef,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** What deleting `items` would free; asked again each time a dialog opens. */
export function useDeletionPreview(items: readonly DeletionRef[], { enabled = true } = {}) {
  return useQuery({
    queryKey: queryKeys.deletionPreview(items),
    queryFn: () => previewDeletion([...items]),
    enabled: enabled && items.length > 0,
    staleTime: 0,
    gcTime: 0,
  });
}

/** Deleting changes lists, sizes, and storage everywhere: everything is fetched again, and the
 * deleted projects and series are dropped from the cache first (they would answer 404). */
function refreshAfterDeletion(queryClient: QueryClient, deleted: readonly DeletionRef[]) {
  for (const item of deleted) {
    if (item.type === "project") {
      queryClient.removeQueries({ queryKey: queryKeys.project(item.id), exact: true });
    } else if (item.type === "series") {
      queryClient.removeQueries({ queryKey: queryKeys.series(item.id), exact: true });
    }
  }
  void queryClient.invalidateQueries();
}

export function useDeleteItems() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (items: DeletionRef[]) => deleteItems(items),
    onSuccess: (result) => refreshAfterDeletion(queryClient, result.deleted),
  });
}

export function useCleanup() {
  return useQuery({ queryKey: queryKeys.cleanup, queryFn: getCleanup, staleTime: 0 });
}

export function useRunCleanup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (items: CleanupRef[]) => runCleanup(items),
    onSuccess: () => void queryClient.invalidateQueries(),
  });
}

export function useVoiceSamples() {
  return useQuery({ queryKey: queryKeys.voiceSamples, queryFn: getVoiceSamples });
}

export function useDeleteVoiceSamples() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteVoiceSamples,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["account"] }),
  });
}

export function useDeleteThumbnails(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => deleteThumbnails(projectId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.publishKit(projectId) });
      void queryClient.invalidateQueries({ queryKey: ["account"] });
    },
  });
}

export function useDeletePublishKit(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => deletePublishKit(projectId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.publishKit(projectId) });
      void queryClient.invalidateQueries({ queryKey: ["account"] });
    },
  });
}
