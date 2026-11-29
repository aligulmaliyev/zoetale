"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { addQueuedJobs, refreshProject } from "@/hooks/use-project";
import {
  type CaptionStyle,
  approveRender,
  getHealth,
  listRenderVersions,
  restoreRenderVersion,
  startRender,
  type ProjectRead,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** Server capabilities (from `/health`), e.g. whether subtitles can be burned in. */
export function useServerCapabilities() {
  return useQuery({ queryKey: queryKeys.health, queryFn: getHealth, staleTime: 60_000 });
}

export function useStartRender(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      burnSubtitles,
      captionStyle,
    }: {
      burnSubtitles: boolean;
      captionStyle: CaptionStyle;
    }) => startRender(projectId, { burnSubtitles, captionStyle }),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      // The new version starts as `generating`; show it without waiting for the job.
      return refreshProject(queryClient, projectId);
    },
  });
}

/** Approves the current render; the server moves the project to `completed`. */
export function useApproveRender(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationFn: () => approveRender(projectId),
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousProject = queryClient.getQueryData<ProjectRead>(projectKey);
      if (previousProject?.current_render) {
        queryClient.setQueryData<ProjectRead>(projectKey, {
          ...previousProject,
          current_render: { ...previousProject.current_render, status: "approved" },
        });
      }
      return { previousProject };
    },
    onError: (_error, _variables, context) => {
      if (context?.previousProject) {
        queryClient.setQueryData(projectKey, context.previousProject);
      }
    },
    onSuccess: (project) => {
      queryClient.setQueryData(projectKey, project);
      return queryClient.invalidateQueries({ queryKey: queryKeys.projects, exact: true });
    },
  });
}

/** M36: every render version of the project, loaded only while `isEnabled`. */
export function useRenderVersions(projectId: string, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.renderVersions(projectId),
    queryFn: () => listRenderVersions(projectId),
    enabled: isEnabled,
  });
}

export function useRestoreRender(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (assetId: string) => restoreRenderVersion(projectId, assetId),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
      void queryClient.invalidateQueries({ queryKey: queryKeys.renderVersions(projectId) });
      return refreshProject(queryClient, projectId);
    },
  });
}
