"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { addQueuedJobs } from "@/hooks/use-project";
import {
  generatePublishKit,
  generateThumbnail,
  getPublishKit,
  updatePublishKit,
  type PublishKitUpdate,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

export function usePublishKit(projectId: string) {
  return useQuery({
    queryKey: queryKeys.publishKit(projectId),
    queryFn: () => getPublishKit(projectId),
  });
}

export function useGeneratePublishKit(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => generatePublishKit(projectId),
    onSuccess: (job) => addQueuedJobs(queryClient, projectId, [job]),
  });
}

export function useGenerateThumbnail(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => generateThumbnail(projectId),
    onSuccess: (job) => addQueuedJobs(queryClient, projectId, [job]),
  });
}

export function useUpdatePublishKit(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: PublishKitUpdate) => updatePublishKit(projectId, body),
    onSuccess: (kit) => queryClient.setQueryData(queryKeys.publishKit(projectId), kit),
  });
}
