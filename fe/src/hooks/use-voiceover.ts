"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addQueuedJobs,
  approvalMutationKey,
  refreshProject,
  setSceneInCache,
} from "@/hooks/use-project";
import {
  approveAudio,
  fetchMediaBytes,
  fetchMediaText,
  generateAudio,
  listSceneAudioVersions,
  restoreSceneAudioVersion,
  regenerateAudio,
  updateProject,
  type PronunciationEntry,
  type ProjectRead,
  type ProjectUpdate,
  type SceneRead,
  type RegenerateReasonBody,
  type SpeechPace,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { parseSrt } from "@/lib/subtitles";
import { waveformPeaks } from "@/lib/waveform";
import type { VoiceChoice } from "@/lib/tts-providers";

/**
 * M36: the bars of a speech file's waveform, decoded by the browser (a versioned URL never
 * changes). Null where the browser cannot decode audio (no Web Audio, e.g. tests).
 */
export function useWaveform(fileUrl: string | null) {
  return useQuery({
    queryKey: queryKeys.waveform(fileUrl ?? ""),
    queryFn: async () => {
      const Context = typeof window === "undefined" ? undefined : window.OfflineAudioContext;
      if (Context === undefined) {
        return null;
      }
      const bytes = await fetchMediaBytes(fileUrl ?? "");
      const buffer = await new Context(1, 1, 44100).decodeAudioData(bytes);
      return waveformPeaks(buffer.getChannelData(0));
    },
    enabled: fileUrl !== null,
    staleTime: Infinity,
    retry: false,
  });
}

/** Parsed subtitles of an audio version; a versioned URL never changes, so it is never stale. */
export function useSubtitles(subtitleUrl: string | null) {
  return useQuery({
    queryKey: queryKeys.subtitles(subtitleUrl ?? ""),
    queryFn: async () => parseSrt(await fetchMediaText(subtitleUrl ?? "")),
    enabled: subtitleUrl !== null,
    staleTime: Infinity,
  });
}

export function useGenerateAudio(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (includeExisting: boolean) => generateAudio(projectId, { includeExisting }),
    onSuccess: (jobs) => {
      addQueuedJobs(queryClient, projectId, jobs);
      // New versions start as `generating`; show them without waiting for the jobs.
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useRegenerateAudio(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, reason }: { sceneId: string; reason?: RegenerateReasonBody }) =>
      regenerateAudio(sceneId, reason),
    onSuccess: (job) => {
      addQueuedJobs(queryClient, projectId, [job]);
      return refreshProject(queryClient, projectId);
    },
  });
}

export function useApproveAudio(projectId: string) {
  const queryClient = useQueryClient();
  const projectKey = queryKeys.project(projectId);
  return useMutation({
    mutationKey: approvalMutationKey(projectId),
    mutationFn: approveAudio,
    onMutate: async (sceneId: string) => {
      await queryClient.cancelQueries({ queryKey: projectKey, exact: true });
      const previousScene = queryClient
        .getQueryData<ProjectRead>(projectKey)
        ?.scenes.find((scene) => scene.id === sceneId);
      if (previousScene?.current_audio) {
        const audio = { ...previousScene.current_audio, status: "approved" as const };
        setSceneInCache(queryClient, projectId, { ...previousScene, current_audio: audio });
      }
      return { previousScene };
    },
    onError: (_error, _sceneId, context) => {
      if (context?.previousScene) {
        setSceneInCache(queryClient, projectId, context.previousScene);
      }
    },
    onSuccess: (scene: SceneRead) => setSceneInCache(queryClient, projectId, scene),
  });
}

function useUpdateProjectSettings<Variables>(
  projectId: string,
  toBody: (variables: Variables) => ProjectUpdate,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (variables: Variables) => updateProject(projectId, toBody(variables)),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(projectId), project);
      // A provider change (M28) may record a voice replacement.
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceReplacements(projectId) });
      return queryClient.invalidateQueries({ queryKey: queryKeys.projects, exact: true });
    },
  });
}

/**
 * Changes the project's voice; the existing audio goes back to draft (the result lists it in
 * `invalidations`).
 */
export function useUpdateVoice(projectId: string) {
  return useUpdateProjectSettings(projectId, (choice: VoiceChoice) =>
    choice.ttsProvider === undefined
      ? { voice_name: choice.voiceName }
      : // M28: a new provider; no voice picked means its default one.
        {
          tts_provider: choice.ttsProvider,
          ...(choice.voiceName === "" ? {} : { voice_name: choice.voiceName }),
        },
  );
}

/** Changes the narration style; the existing audio goes back to draft. */
export function useUpdateNarrationStyle(projectId: string) {
  return useUpdateProjectSettings(projectId, (narrationStyle: string) => ({
    narration_style: narrationStyle,
  }));
}

/** M37: how fast the narrator speaks; its speech goes back to draft. */
export function useUpdateSpeechPace(projectId: string) {
  return useUpdateProjectSettings(projectId, (speechPace: SpeechPace) => ({
    speech_pace: speechPace,
  }));
}

/** M36: the narrator's pronunciation list; speech saying a changed word goes back to draft. */
export function useUpdatePronunciations(projectId: string) {
  return useUpdateProjectSettings(projectId, (pronunciations: PronunciationEntry[]) => ({
    pronunciations,
  }));
}

/** M36: every audio version of a narration scene, loaded only while `isEnabled`. */
export function useSceneAudioVersions(sceneId: string, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.sceneAudioVersions(sceneId),
    queryFn: () => listSceneAudioVersions(sceneId),
    enabled: isEnabled,
  });
}

export function useRestoreSceneAudio(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ sceneId, assetId }: { sceneId: string; assetId: string }) =>
      restoreSceneAudioVersion(sceneId, assetId),
    onSuccess: (result, { sceneId }) => {
      setSceneInCache(queryClient, projectId, result.scene);
      void queryClient.invalidateQueries({ queryKey: queryKeys.sceneAudioVersions(sceneId) });
      return refreshProject(queryClient, projectId);
    },
  });
}
