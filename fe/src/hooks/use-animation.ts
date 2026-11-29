"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addQueuedJobs,
  approvalMutationKey,
  refreshProject,
  setSceneInCache,
} from "@/hooks/use-project";
import {
  continueClip,
  cutCleanClipPart,
  detectImageRegions,
  getClipContinuation,
  getClipSound,
  generateClipSound,
  updateImageRegions,
  type CharacterRegionEdit,
  uploadSceneClip,
  type ClipSource,
  approveClip,
  approveEndFrame,
  estimateClips,
  generateEndFrame,
  generateClips,
  generateMotionPrompts,
  getClipsEta,
  setAutoClips,
  getProjectSpending,
  getSeriesSpending,
  getAudioMix,
  getVideoPricing,
  listClipVersions,
  regenerateClip,
  restoreClipAmbience,
  restoreClipVersion,
  updateScene,
  type AmbientMode,
  type ClipEstimateScope,
  type EndFrameMode,
  type ProjectRead,
  type SceneRead,
  type RegenerateReasonBody,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** The plan and cost of the clips before anything is queued; refetched with the project. */
export function useClipEstimate(projectId: string, scope: ClipEstimateScope, isEnabled = true) {
  return useQuery({
    queryKey: queryKeys.clipEstimate(projectId, scope),
    queryFn: () => estimateClips(projectId, scope),
    enabled: isEnabled,
  });
}

/** M36: the project's clips being made and their time left (estimates), every 5 s while
 * `isEnabled` (the caller passes whether a clip job of the project is active). */
export function useClipsEta(projectId: string | null, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.clipsEta(projectId ?? ""),
    queryFn: () => getClipsEta(projectId ?? ""),
    enabled: isEnabled && projectId !== null,
    refetchInterval: isEnabled ? CLIPS_ETA_POLL_MS : false,
  });
}

const CLIPS_ETA_POLL_MS = 5000;

/** Prices change only with the server's configuration. */
export function useVideoPricing() {
  return useQuery({
    queryKey: queryKeys.videoPricing,
    queryFn: getVideoPricing,
    staleTime: Infinity,
  });
}

/** The ambience mix changes only with the server's configuration. */
export function useAudioMix() {
  return useQuery({ queryKey: queryKeys.audioMix, queryFn: getAudioMix, staleTime: Infinity });
}

/** Keep, drop, or follow the default (null); the result lists what became stale. */
export function useSetAmbientMode(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, mode }: { sceneId: string; mode: AmbientMode | null }) =>
      updateScene(sceneId, { ambient_mode: mode }),
    onSuccess: (result) => {
      setSceneInCache(queryClient, projectId, result.scene);
      return refreshProject(queryClient, projectId);
    },
  });
}

/** Budget mode: the scene's next clip is a free camera move (`camera`) or a video-model
 * clip (`ai`); the estimates change with it. */
export function useSetClipSource(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, source }: { sceneId: string; source: ClipSource }) =>
      updateScene(sceneId, { clip_source: source }),
    onSuccess: (result) => {
      setSceneInCache(queryClient, projectId, result.scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipEstimates(projectId) });
      // Lip-sync with several characters may have queued finding them on the image: the
      // card shows it as soon as the change is saved.
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.activeJobs(projectId) }),
        refreshProject(queryClient, projectId),
      ]);
    },
  });
}

/** M33: the end frame switched on or off (an AI clip goes back to draft), or its end state
 * edited (applies to the next end frame). */
export function useSetEndFrame(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      endFrame,
      endState,
    }: {
      sceneId: string;
      endFrame?: EndFrameMode;
      endState?: string;
    }) =>
      updateScene(sceneId, {
        ...(endFrame !== undefined ? { end_frame: endFrame } : {}),
        ...(endState !== undefined ? { end_state: endState } : {}),
      }),
    onSuccess: (result) => {
      setSceneInCache(queryClient, projectId, result.scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipEstimates(projectId) });
      return refreshProject(queryClient, projectId);
    },
  });
}

/** M33: a new end-frame image (the image price); the card shows it when the job is done. */
export function useGenerateEndFrame(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sceneId: string) => generateEndFrame(sceneId),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return refreshProject(queryClient, projectId);
    },
    onError: () => refreshProject(queryClient, projectId),
  });
}

export function useApproveEndFrame(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sceneId: string) => approveEndFrame(sceneId),
    onSuccess: (scene: SceneRead) => {
      setSceneInCache(queryClient, projectId, scene);
      return queryClient.invalidateQueries({ queryKey: queryKeys.clipEstimates(projectId) });
    },
  });
}

/** "Detect again": the characters on the scene's image are found again by a job. */
export function useDetectRegions(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (sceneId: string) => detectImageRegions(sceneId),
    onSuccess: (job) => addQueuedJobs(queryClient, projectId, [job]),
  });
}

/** The user's boxes; the result lists what became stale (a lip-sync clip made with others). */
export function useSaveRegions(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, regions }: { sceneId: string; regions: CharacterRegionEdit[] }) =>
      updateImageRegions(sceneId, regions),
    onSuccess: (result) => {
      setSceneInCache(queryClient, projectId, result.scene);
      return refreshProject(queryClient, projectId);
    },
  });
}

/** The user's own video as the scene's clip; a free job checks and converts it. */
export function useUploadSceneClip(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, file }: { sceneId: string; file: File }) =>
      uploadSceneClip(sceneId, file),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return refreshProject(queryClient, projectId);
    },
  });
}

/** Queues "Restore ambience" (free); the clip gets it when the job finishes. */
export function useRestoreAmbience(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, clipId }: { sceneId: string; clipId: string }) =>
      restoreClipAmbience(sceneId, clipId),
    onSuccess: (job) => addQueuedJobs(queryClient, projectId, [job]),
  });
}

export function useProjectSpending(projectId: string) {
  return useQuery({
    queryKey: queryKeys.projectSpending(projectId),
    queryFn: () => getProjectSpending(projectId),
  });
}

export function useSeriesSpending(seriesId: string | null) {
  return useQuery({
    queryKey: queryKeys.seriesSpending(seriesId ?? ""),
    queryFn: () => getSeriesSpending(seriesId ?? ""),
    enabled: seriesId !== null,
  });
}

export function useClipVersions(sceneId: string, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.clipVersions(sceneId),
    queryFn: () => listClipVersions(sceneId),
    enabled: isEnabled,
  });
}

export function useGenerateMotionPrompts(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: { includeExisting: boolean; sceneIds?: string[]; fixIssues?: boolean }) =>
      generateMotionPrompts(projectId, request),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useGenerateClips(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      includeExisting,
      expectedCostUsd,
    }: {
      includeExisting: boolean;
      expectedCostUsd: number;
    }) => generateClips(projectId, { includeExisting, expectedCostUsd }),
    onSuccess: (jobs) => {
      addQueuedJobs(queryClient, projectId, jobs);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allImageVersions });
      return refreshProject(queryClient, projectId);
    },
    // A new estimate (cost_changed) or budget (budget_exceeded) must be shown next.
    onError: () => refreshProject(queryClient, projectId),
  });
}

/** M36, narration: clips started early, within the total the user saw (`cost_changed`
 * refetches the estimate). Clips of scenes already ready are queued at once. */
export function useSetAutoClips(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (args: { isEnabled: boolean; expectedCostUsd: number | null }) =>
      setAutoClips(projectId, args),
    onSuccess: (jobs) => {
      addQueuedJobs(queryClient, projectId, jobs);
      return refreshProject(queryClient, projectId);
    },
    onError: () => refreshProject(queryClient, projectId),
  });
}

export function useRegenerateClip(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      expectedCostUsd,
      reason,
    }: {
      sceneId: string;
      expectedCostUsd: number;
      reason?: RegenerateReasonBody;
    }) => regenerateClip(sceneId, expectedCostUsd, reason),
    onSuccess: (job, { sceneId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
    onError: () => refreshProject(queryClient, projectId),
  });
}

/** Asked only for a failed clip: can it keep its finished segments, and at what price. */
export function useClipContinuation(sceneId: string, clipId: string | null) {
  return useQuery({
    queryKey: queryKeys.clipContinuation(clipId ?? ""),
    queryFn: () => getClipContinuation(sceneId, clipId ?? ""),
    enabled: clipId !== null,
  });
}

const SOUND_POLL_INTERVAL_MS = 2000;

/** M31: the clip's sound offer; polled while its sound is being made. */
export function useClipSound(sceneId: string, clipId: string | null) {
  return useQuery({
    queryKey: queryKeys.clipSound(clipId ?? ""),
    queryFn: () => getClipSound(sceneId, clipId ?? ""),
    enabled: clipId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.latest_job?.status;
      return status === "queued" || status === "running" ? SOUND_POLL_INTERVAL_MS : false;
    },
  });
}

export function useGenerateClipSound(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      clipId,
      expectedCostUsd,
    }: {
      sceneId: string;
      clipId: string;
      expectedCostUsd: number;
    }) => generateClipSound(sceneId, clipId, expectedCostUsd),
    onSuccess: (job, { clipId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return queryClient.invalidateQueries({ queryKey: queryKeys.clipSound(clipId) });
    },
    onError: (_error, { clipId }) =>
      queryClient.invalidateQueries({ queryKey: queryKeys.clipSound(clipId) }),
  });
}

export function useContinueClip(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      sceneId,
      clipId,
      expectedCostUsd,
    }: {
      sceneId: string;
      clipId: string;
      expectedCostUsd: number;
    }) => continueClip(sceneId, clipId, expectedCostUsd),
    onSuccess: (job, { sceneId, clipId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipVersions(sceneId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipContinuation(clipId) });
      return refreshProject(queryClient, projectId);
    },
    onError: () => refreshProject(queryClient, projectId),
  });
}

/** M37 "Use the clean part" (free): a new clip version cut before someone walked in. */
export function useCleanPart(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, clipId }: { sceneId: string; clipId: string }) =>
      cutCleanClipPart(sceneId, clipId),
    onSuccess: (job, { sceneId }) => {
      addQueuedJobs(queryClient, projectId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
    onError: () => refreshProject(queryClient, projectId),
  });
}

export function useApproveClip(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveClip,
    onMutate: async (sceneId: string) => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousScene = queryClient
        .getQueryData<ProjectRead>(projectKey)
        ?.scenes.find((scene) => scene.id === sceneId);
      if (previousScene?.current_clip) {
        const clip = { ...previousScene.current_clip, status: "approved" as const };
        setSceneInCache(queryClient, projectId, { ...previousScene, current_clip: clip });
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
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipVersions(scene.id) });
    },
  });
}

export function useRestoreClipVersion(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, assetId }: { sceneId: string; assetId: string }) =>
      restoreClipVersion(sceneId, assetId),
    onSuccess: (result, { sceneId }) => {
      setSceneInCache(queryClient, projectId, result.scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.clipVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
  });
}
