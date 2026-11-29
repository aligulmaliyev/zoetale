"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addQueuedJobs,
  approvalMutationKey,
  refreshProject,
  setSceneInCache,
} from "@/hooks/use-project";
import {
  addCastMember,
  addLine,
  approveLineAudio,
  approveSceneLinesAudio,
  deleteLine,
  listLineAudioVersions,
  restoreLineAudioVersion,
  regenerateLineAudio,
  removeCastMember,
  replaceCastMember,
  reopenEpisode,
  updateCastLook,
  updateLine,
  updateScene,
  type CastLook,
  type DialogueLineRead,
  type LineCreate,
  type LineUpdate,
  type ProjectRead,
  type SceneRead,
  type RegenerateReasonBody,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

function replaceLine(project: ProjectRead, line: DialogueLineRead): ProjectRead {
  return {
    ...project,
    scenes: project.scenes.map((scene) =>
      scene.id === line.scene_id
        ? { ...scene, lines: scene.lines.map((item) => (item.id === line.id ? line : item)) }
        : scene,
    ),
  };
}

function setLineInCache(
  queryClient: ReturnType<typeof useQueryClient>,
  projectId: string,
  line: DialogueLineRead,
) {
  queryClient.setQueryData<ProjectRead>(queryKeys.project(projectId), (project) =>
    project ? replaceLine(project, line) : project,
  );
}

/** Reopens a completed episode; the result lists what changed since it was completed. */
export function useReopenEpisode(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => reopenEpisode(projectId),
    // The response is the project plus `invalidations`; the page shows those.
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useAddCastMember(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (characterId: string) => addCastMember(projectId, characterId),
    onSuccess: (project) => queryClient.setQueryData(queryKeys.project(projectId), project),
  });
}

export function useRemoveCastMember(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (characterId: string) => removeCastMember(projectId, characterId),
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

/** M34b: a narration cast member's look; the images of its scenes go to draft. */
export function useSetCastLook(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, look }: { characterId: string; look: CastLook }) =>
      updateCastLook(projectId, characterId, look),
    onSuccess: (result) => queryClient.setQueryData(queryKeys.project(projectId), result),
  });
}

/** M37: a narration cast member replaced by another library character. */
export function useReplaceCastMember(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, withId }: { characterId: string; withId: string }) =>
      replaceCastMember(projectId, characterId, withId),
    onSuccess: (result) => queryClient.setQueryData(queryKeys.project(projectId), result),
  });
}

/** The characters shown in a scene's image, in reference order. */
export function useSetSceneCharacters(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, characterIds }: { sceneId: string; characterIds: string[] }) =>
      updateScene(sceneId, { character_ids: characterIds }),
    onSuccess: (result) => {
      setSceneInCache(queryClient, projectId, result.scene);
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useAddLine(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, body }: { sceneId: string; body: LineCreate }) =>
      addLine(sceneId, body),
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

/** Text, style, speaker, or position; the scene script and line audio follow (§5). */
export function useUpdateLine(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ lineId, changes }: { lineId: string; changes: LineUpdate }) =>
      updateLine(lineId, changes),
    onSuccess: (result) => {
      setLineInCache(queryClient, projectId, result.line);
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useDeleteLine(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteLine,
    onSuccess: () => refreshProject(queryClient, projectId),
  });
}

export function useRegenerateLineAudio(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ lineId, reason }: { lineId: string; reason?: RegenerateReasonBody }) =>
      regenerateLineAudio(lineId, reason),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useApproveLineAudio(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveLineAudio,
    onMutate: async (lineId: string) => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousProject = queryClient.getQueryData<ProjectRead>(projectKey);
      const line = previousProject?.scenes
        .flatMap((scene) => scene.lines)
        .find((item) => item.id === lineId);
      if (line?.current_audio) {
        setLineInCache(queryClient, projectId, {
          ...line,
          current_audio: { ...line.current_audio, status: "approved" },
        });
      }
      return { previousProject };
    },
    onError: (_error, _lineId, context) => {
      if (context?.previousProject) {
        queryClient.setQueryData(projectKey, context.previousProject);
      }
    },
    onSuccess: (line) => setLineInCache(queryClient, projectId, line),
  });
}

/** Approves every line audio of a scene that waits for review. */
export function useApproveSceneLines(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveSceneLinesAudio,
    onSuccess: (scene: SceneRead) => setSceneInCache(queryClient, projectId, scene),
  });
}

/** M36: every audio version of a dialogue line, loaded only while `isEnabled`. */
export function useLineAudioVersions(lineId: string, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.lineAudioVersions(lineId),
    queryFn: () => listLineAudioVersions(lineId),
    enabled: isEnabled,
  });
}

export function useRestoreLineAudio(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ lineId, assetId }: { lineId: string; assetId: string }) =>
      restoreLineAudioVersion(lineId, assetId),
    onSuccess: (result, { lineId }) => {
      setLineInCache(queryClient, projectId, result.line);
      void queryClient.invalidateQueries({ queryKey: queryKeys.lineAudioVersions(lineId) });
      return refreshProject(queryClient, projectId);
    },
  });
}
