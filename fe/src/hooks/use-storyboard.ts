"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addQueuedJobs,
  approvalMutationKey,
  refreshProject,
  setSceneInCache,
} from "@/hooks/use-project";
import {
  uploadSceneImage,
  approveImage,
  generateImages,
  listImageVersions,
  regenerateImage,
  restoreImageVersion,
  type ProjectRead,
  type SceneRead,
  type RegenerateReasonBody,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** Every image version of a scene, loaded only while `isEnabled` (history is opened). */
export function useImageVersions(sceneId: string, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.imageVersions(sceneId),
    queryFn: () => listImageVersions(sceneId),
    enabled: isEnabled,
  });
}

export function useGenerateImages(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (skipReference: boolean) => generateImages(projectId, { skipReference }),
    onSuccess: (result) => {
      addQueuedJobs(queryClient, projectId, result.jobs);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allImageVersions });
      // New versions start as `generating`; show them without waiting for the jobs.
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useRegenerateImage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, reason }: { sceneId: string; reason?: RegenerateReasonBody }) =>
      regenerateImage(sceneId, undefined, reason),
    onSuccess: (job, { sceneId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.imageVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
  });
}

/** The user's own image as the scene's new version (waiting for review). */
export function useUploadSceneImage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      file,
      hasLikenessConsent,
    }: {
      sceneId: string;
      file: File;
      hasLikenessConsent: boolean;
    }) => uploadSceneImage(sceneId, file, hasLikenessConsent),
    onSuccess: (scene) => {
      setSceneInCache(queryClient, projectId, scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.imageVersions(scene.id) });
      return refreshProject(queryClient, projectId);
    },
  });
}

/** A new image version made by editing the current one with an instruction (M36: or an
 * earlier scene's approved image, `sourceSceneId`). */
export function useEditImage(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      instruction,
      sourceSceneId,
    }: {
      sceneId: string;
      instruction: string;
      sourceSceneId?: string;
    }) => regenerateImage(sceneId, instruction, undefined, sourceSceneId),
    onSuccess: (job, { sceneId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.imageVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useApproveImage(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveImage,
    onMutate: async (sceneId: string) => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousScene = queryClient
        .getQueryData<ProjectRead>(projectKey)
        ?.scenes.find((scene) => scene.id === sceneId);
      if (previousScene?.current_image) {
        const image = { ...previousScene.current_image, status: "approved" as const };
        setSceneInCache(queryClient, projectId, { ...previousScene, current_image: image });
      }
      return { previousScene };
    },
    onError: (_error, _sceneId, context) => {
      if (context?.previousScene) {
        setSceneInCache(queryClient, projectId, context.previousScene);
      }
    },
    onSuccess: (scene: SceneRead) => {
      setSceneInCache(queryClient, projectId, scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.imageVersions(scene.id) });
    },
  });
}

export function useRestoreImageVersion(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, assetId }: { sceneId: string; assetId: string }) =>
      restoreImageVersion(sceneId, assetId),
    onSuccess: (result, { sceneId }) => {
      setSceneInCache(queryClient, projectId, result.scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.imageVersions(sceneId) });
      // The render and the project stage may have changed too.
      return refreshProject(queryClient, projectId);
    },
  });
}
