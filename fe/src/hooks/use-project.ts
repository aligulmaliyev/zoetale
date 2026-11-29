"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import {
  type ScriptGenerate,
  addScene,
  cancelJob,
  getProjectEstimates,
  getSeriesEstimates,
  advanceProject,
  approveProjectPending,
  approveProjectScript,
  approveSceneScript,
  createProject,
  deleteProject,
  deleteScene,
  generateScript,
  getProject,
  listProjects,
  listReviewQueue,
  mergeNextScene,
  reuseLineAudio,
  reuseSceneVersion,
  rewriteScene,
  splitScene,
  listTtsProviders,
  listVoices,
  updateProject,
  updateScene,
  type JobRead,
  type PendingKind,
  type ProjectCreate,
  type ProjectRead,
  type ProjectUpdate,
  type ProjectSummary,
  type ReusableKind,
  type LineChangeRead,
  type SceneChangeRead,
  type RecurringSubjectUpdate,
  type SceneCreate,
  type SceneRead,
  type SceneUpdate,
  type TtsProviderName,
} from "@/lib/api-client";
import { waitForJob } from "@/lib/jobs";
import { withPendingApproved } from "@/lib/pending";
import { queryKeys } from "@/lib/query-keys";
import {
  ELEVENLABS_TTS,
  isElevenLabsVoiceId,
  isTtsAvailable,
  voiceDisplayName,
} from "@/lib/tts-providers";

export function useProjects() {
  return useQuery({ queryKey: queryKeys.projects, queryFn: listProjects });
}

export function useReviewQueue() {
  return useQuery({ queryKey: queryKeys.reviewQueue, queryFn: listReviewQueue });
}

export function useProject(projectId: string, { enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: queryKeys.project(projectId),
    queryFn: () => getProject(projectId),
    enabled,
  });
}

/** Voices of one TTS provider; `enabled: false` for a provider that is not available. */
export function useVoices(
  provider: TtsProviderName,
  language: string,
  { enabled = true }: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: queryKeys.voices(provider, language),
    queryFn: () => listVoices(provider, language),
    enabled: enabled && language !== "",
    staleTime: Infinity,
  });
}

/** Every TTS provider with its availability; it only changes when the server restarts. */
export function useTtsProviders({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: queryKeys.ttsProviders,
    queryFn: listTtsProviders,
    staleTime: Infinity,
    enabled,
  });
}

/**
 * A voice's name in the interface, whatever its provider (a voice replacement may name both):
 * an ElevenLabs voice by its name when this server offers ElevenLabs, any other voice by its
 * ID ("Kore"). The ElevenLabs voices are read only when one of `voiceIds` is an ElevenLabs ID
 * (the list is cached); until they are, and for a voice the list lacks, the ID is shown.
 */
export function useVoiceNames(
  language: string,
  voiceIds: readonly string[],
): (voiceId: string) => string {
  const hasElevenLabs = voiceIds.some(isElevenLabsVoiceId);
  const providers = useTtsProviders({ enabled: hasElevenLabs });
  const voices = useVoices(ELEVENLABS_TTS, language, {
    enabled: hasElevenLabs && isTtsAvailable(providers.data, ELEVENLABS_TTS),
  });
  return (voiceId) =>
    isElevenLabsVoiceId(voiceId) ? voiceDisplayName(voiceId, ELEVENLABS_TTS, voices.data) : voiceId;
}

function invalidateProjectList(queryClient: QueryClient) {
  return queryClient.invalidateQueries({ queryKey: queryKeys.projects, exact: true });
}

/**
 * Refetches the project (stage, other scenes, render) after a change on the server, with
 * what depends on it: clip estimates and what was spent (its series' too).
 */
/** Every approval of the project's scenes, images, voice, and clips carries it, so Continue can
 * wait for an approval still in flight. */
export function approvalMutationKey(projectId: string) {
  return ["projects", projectId, "approve"] as const;
}

/**
 * The project as the server has it once every approval sent from this page has been answered:
 * Continue checks its gate on it. Read earlier, it can miss an approval still in flight ("Approve
 * all", then Continue at once), and that approval's late answer would put back the old stage.
 */
export async function latestProjectAfterApprovals(
  queryClient: QueryClient,
  projectId: string,
): Promise<ProjectRead | undefined> {
  const mutationKey = approvalMutationKey(projectId);
  const isApproving = () => queryClient.isMutating({ mutationKey }) > 0;
  if (isApproving()) {
    await new Promise<void>((resolve) => {
      const unsubscribe = queryClient.getMutationCache().subscribe(() => {
        if (!isApproving()) {
          unsubscribe();
          resolve();
        }
      });
    });
  }
  await refreshProject(queryClient, projectId);
  return queryClient.getQueryData<ProjectRead>(queryKeys.project(projectId));
}

export function refreshProject(queryClient: QueryClient, projectId: string) {
  void invalidateProjectList(queryClient);
  void queryClient.invalidateQueries({ queryKey: queryKeys.clipEstimates(projectId) });
  void queryClient.invalidateQueries({ queryKey: queryKeys.projectSpending(projectId) });
  void queryClient.invalidateQueries({ queryKey: queryKeys.projectEstimates(projectId) });
  void queryClient.invalidateQueries({ queryKey: queryKeys.renderVersions(projectId) });
  const seriesId = queryClient.getQueryData<ProjectRead>(queryKeys.project(projectId))?.series_id;
  if (seriesId) {
    void queryClient.invalidateQueries({ queryKey: queryKeys.seriesSpending(seriesId) });
  }
  return queryClient.invalidateQueries({ queryKey: queryKeys.project(projectId), exact: true });
}

function replaceScene(project: ProjectRead, scene: SceneRead): ProjectRead {
  return {
    ...project,
    scenes: project.scenes.map((item) => (item.id === scene.id ? scene : item)),
  };
}

export function setSceneInCache(queryClient: QueryClient, projectId: string, scene: SceneRead) {
  queryClient.setQueryData<ProjectRead>(queryKeys.project(projectId), (project) =>
    project ? replaceScene(project, scene) : project,
  );
}

export function useCreateProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: ProjectCreate) => createProject(body),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(project.id), project);
      void invalidateProjectList(queryClient);
    },
  });
}

export function useDeleteProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteProject,
    onSuccess: (_result, projectId) => {
      queryClient.setQueryData<ProjectSummary[]>(queryKeys.projects, (projects) =>
        projects?.filter((project) => project.id !== projectId),
      );
      queryClient.removeQueries({ queryKey: queryKeys.project(projectId) });
    },
  });
}

/** Caches newly queued jobs; seeding the active list starts polling right away. */
export function addQueuedJobs(queryClient: QueryClient, projectId: string, queued: JobRead[]) {
  for (const job of queued) {
    queryClient.setQueryData(queryKeys.job(job.id), job);
  }
  queryClient.setQueryData<JobRead[]>(queryKeys.activeJobs(projectId), (jobs) => [
    ...(jobs ?? []),
    ...queued,
  ]);
}

export function useGenerateScript(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body?: ScriptGenerate) => generateScript(projectId, body),
    onSuccess: (job) => addQueuedJobs(queryClient, projectId, [job]),
  });
}

/** Saves narration / image_prompt; the caller decides when (blur, Save, before approve). */
export function useSaveScene(projectId: string) {
  const queryClient = useQueryClient();
  return async (sceneId: string, changes: SceneUpdate) => {
    const result = await updateScene(sceneId, changes);
    setSceneInCache(queryClient, projectId, result.scene);
    void refreshProject(queryClient, projectId);
    return result;
  };
}

/**
 * M33: replaces the narration project's recurring subjects; the images of the scenes showing a
 * changed or deleted one go back to draft (the result lists them in `invalidations`).
 */
export function useUpdateRecurringSubjects(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (subjects: RecurringSubjectUpdate[]) =>
      updateProject(projectId, { recurring_subjects: subjects }),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
      void refreshProject(queryClient, projectId);
    },
  });
}

/** M33: a narration project's quality mode and image candidates (applies to generations
 * started afterwards; nothing is invalidated). */
export function useUpdateQualityMode(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (changes: Pick<ProjectUpdate, "quality_mode" | "image_candidates">) =>
      updateProject(projectId, changes),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
    },
  });
}

/** Release 1.9, narration: numbers and names on clothing in its images (later images only). */
export function useUpdateKitText(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (allowKitText: boolean) =>
      updateProject(projectId, { allow_kit_text: allowKitText }),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
    },
  });
}

export function useApproveScene(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveSceneScript,
    onMutate: async (sceneId: string) => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousScene = queryClient
        .getQueryData<ProjectRead>(projectKey)
        ?.scenes.find((scene) => scene.id === sceneId);
      if (previousScene) {
        setSceneInCache(queryClient, projectId, { ...previousScene, script_status: "approved" });
      }
      return { previousScene };
    },
    onError: (_error, _sceneId, context) => {
      if (context?.previousScene) {
        setSceneInCache(queryClient, projectId, context.previousScene);
      }
    },
    onSuccess: (scene) => setSceneInCache(queryClient, projectId, scene),
  });
}

export function useApproveAllScenes(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: () => approveProjectScript(projectId),
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousProject = queryClient.getQueryData<ProjectRead>(projectKey);
      if (previousProject) {
        queryClient.setQueryData<ProjectRead>(projectKey, {
          ...previousProject,
          scenes: previousProject.scenes.map((scene) => ({
            ...scene,
            script_status: "approved",
          })),
        });
      }
      return { previousProject };
    },
    onError: (_error, _variables, context) => {
      if (context?.previousProject) {
        queryClient.setQueryData(projectKey, context.previousProject);
      }
    },
    onSuccess: (project) => queryClient.setQueryData(projectKey, project),
  });
}

/** "Approve everything waiting" of a stage: optimistic, reconciled with the server's project. */
export function useApprovePending(projectId: string, kind: PendingKind) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: () => approveProjectPending(projectId, kind),
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousProject = queryClient.getQueryData<ProjectRead>(projectKey);
      if (previousProject) {
        queryClient.setQueryData<ProjectRead>(
          projectKey,
          withPendingApproved(previousProject, kind),
        );
      }
      return { previousProject };
    },
    onError: (_error, _variables, context) => {
      if (context?.previousProject) {
        queryClient.setQueryData(projectKey, context.previousProject);
      }
    },
    onSuccess: (project) => queryClient.setQueryData(projectKey, project),
  });
}

export function useAdvanceProject(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => advanceProject(projectId),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
      void invalidateProjectList(queryClient);
    },
  });
}

export function useAddScene(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: SceneCreate) => addScene(projectId, body),
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useReorderScene(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, position }: { sceneId: string; position: number }) =>
      updateScene(sceneId, { position }),
    // Stays pending until the new order is loaded, so ↑/↓ never act on stale positions.
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useDeleteScene(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteScene,
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useSplitScene(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, at }: { sceneId: string; at: number }) => splitScene(sceneId, at),
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useMergeNextScene(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: mergeNextScene,
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

/** Ask for a rewrite of one scene and wait for the suggestion (nothing is changed). */
export function useRewriteScene() {
  return useMutation({
    mutationFn: async ({ sceneId, instruction }: { sceneId: string; instruction: string }) => {
      const queued = await rewriteScene(sceneId, instruction);
      const done = await waitForJob(queued.id);
      if (!done.scene_rewrite) {
        throw new Error("The rewrite is missing from the finished job.");
      }
      return done.scene_rewrite;
    },
  });
}

/** M36: what each paid button of the project costs and what each stage still costs. */
export function useProjectEstimates(projectId: string, isEnabled = true) {
  return useQuery({
    queryKey: queryKeys.projectEstimates(projectId),
    queryFn: () => getProjectEstimates(projectId),
    enabled: isEnabled && projectId !== "",
  });
}

/** M36: the price of one character design view. */
export function useSeriesEstimates(seriesId: string | null) {
  return useQuery({
    queryKey: queryKeys.seriesEstimates(seriesId ?? ""),
    queryFn: () => getSeriesEstimates(seriesId ?? ""),
    enabled: seriesId !== null,
    staleTime: 60_000,
  });
}

/** M36: cancel a queued job; the project (when given) and every job list are refetched. */
export function useCancelJob(projectId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => cancelJob(jobId),
    onSuccess: (job) => {
      // A clip or sound waiting on RunPod stays queued until the runner cancels it there.
      if (job.status === "queued") {
        queryClient.setQueryData<string[]>(queryKeys.cancellingJobs, (ids = []) => [
          ...ids,
          job.id,
        ]);
      }
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.accountActivity });
      if (projectId) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.activeJobs(projectId) });
        void queryClient.invalidateQueries({ queryKey: queryKeys.clipsEta(projectId) });
        void queryClient.invalidateQueries({ queryKey: queryKeys.allImageVersions });
        return refreshProject(queryClient, projectId);
      }
      return undefined;
    },
  });
}

/** M36: the prices of one scene's paid buttons (null until loaded). */
export function useScenePrices(projectId: string, sceneId: string) {
  const { data } = useProjectEstimates(projectId);
  return data?.scenes.find((item) => item.scene_id === sceneId) ?? null;
}

const NO_IDS: string[] = [];

/** M36: the jobs whose cancel was asked and is still on its way (RunPod work). */
export function useCancellingJobIds(): readonly string[] {
  const { data } = useQuery({
    queryKey: queryKeys.cancellingJobs,
    queryFn: () => NO_IDS,
    initialData: NO_IDS,
    staleTime: Infinity,
  });
  return data;
}

/** M36: "Use this version again": a draft current version (image, end frame, clip, scene
 * audio, or a line's audio) goes back to review when nothing it was made from changed. */
export function useReuseVersion(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (
      target: { kind: ReusableKind; sceneId: string } | { kind: "line_audio"; lineId: string },
    ): Promise<SceneChangeRead | LineChangeRead> =>
      target.kind === "line_audio"
        ? reuseLineAudio(target.lineId)
        : reuseSceneVersion(target.sceneId, target.kind),
    onSuccess: (result) => {
      if ("scene" in result) {
        setSceneInCache(queryClient, projectId, result.scene);
      }
      // Version lists of images, clips, and audio all live under "scenes".
      void queryClient.invalidateQueries({ queryKey: queryKeys.allImageVersions });
      return refreshProject(queryClient, projectId);
    },
  });
}
