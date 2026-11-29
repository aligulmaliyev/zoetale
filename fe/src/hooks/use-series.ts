"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useAnnounceFinishedJobs } from "@/hooks/use-job-notifications";

import {
  addCharacter,
  applyVoiceCandidate,
  applyVoiceSuggestion,
  draftCharacter,
  listVoiceSuggestions,
  suggestVoices,
  designVoice,
  discardVoiceCandidate,
  getVoiceDesignStatus,
  listVoiceCandidates,
  approveDesign,
  createEpisode,
  createSeries,
  deleteCharacter,
  deleteSeries,
  deleteLocation,
  deleteStyleImage,
  dismissVoiceReplacement,
  generateTurnaround,
  getSeries,
  listActiveSeriesJobs,
  listDesignVersions,
  listEpisodes,
  listSeries,
  listVoiceReplacements,
  previewVoice,
  regenerateDesign,
  restoreDesignVersion,
  setCharacterArchived,
  updateCharacter,
  updateSeries,
  saveSceneAsLocation,
  updateLocation,
  uploadLocation,
  uploadStyleImage,
  type CharacterCreate,
  type CharacterRead,
  type CharacterUpdate,
  type CharacterView,
  type EpisodeCreate,
  type JobRead,
  type LocationUpdate,
  type LocationUpload,
  type SeriesCreate,
  type SeriesRead,
  type SeriesSummary,
  type SeriesUpdate,
  type VoiceReplacementOwner,
  type VoiceReplacementRead,
} from "@/lib/api-client";
import { waitForJob } from "@/lib/jobs";
import { queryKeys } from "@/lib/query-keys";

const POLL_INTERVAL_MS = 2000;
const NO_JOBS: JobRead[] = [];
const NO_REPLACEMENTS: VoiceReplacementRead[] = [];

export function useSeriesList() {
  return useQuery({ queryKey: queryKeys.seriesList, queryFn: listSeries });
}

export function useSeries(seriesId: string | null) {
  return useQuery({
    queryKey: queryKeys.series(seriesId ?? ""),
    queryFn: () => getSeries(seriesId ?? ""),
    enabled: seriesId !== null,
  });
}

export function useEpisodes(seriesId: string) {
  return useQuery({
    queryKey: queryKeys.episodes(seriesId),
    queryFn: () => listEpisodes(seriesId),
  });
}

/** Refetches the series (characters, readiness) and every project: a series or character
 * change can invalidate audio and images of its episodes in progress. */
export function refreshSeries(queryClient: QueryClient, seriesId: string) {
  void queryClient.invalidateQueries({ queryKey: queryKeys.seriesList, exact: true });
  void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
  return queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) });
}

function setCharacterInCache(queryClient: QueryClient, character: CharacterRead) {
  queryClient.setQueryData<SeriesRead>(queryKeys.series(character.series_id), (series) =>
    series
      ? {
          ...series,
          characters: series.characters.map((item) =>
            item.id === character.id ? character : item,
          ),
        }
      : series,
  );
}

/**
 * Undismissed voice replacement notices of a series or a narration project (voices never change
 * silently). `dismiss` hides every given notice on the server.
 */
export function useVoiceReplacements(owner: VoiceReplacementOwner | null) {
  const queryClient = useQueryClient();
  const ownerId = owner === null ? "" : "seriesId" in owner ? owner.seriesId : owner.projectId;
  const key = queryKeys.voiceReplacements(ownerId);
  const query = useQuery({
    queryKey: key,
    queryFn: () => (owner === null ? Promise.resolve([]) : listVoiceReplacements(owner)),
    enabled: owner !== null,
  });
  const dismiss = useMutation({
    mutationFn: (ids: string[]) => Promise.all(ids.map((id) => dismissVoiceReplacement(id))),
    onSettled: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  return {
    replacements: query.data ?? NO_REPLACEMENTS,
    dismiss: (ids: string[]) => dismiss.mutate(ids),
    isDismissing: dismiss.isPending,
    dismissError: dismiss.error,
  };
}

export function useCreateSeries() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: SeriesCreate) => createSeries(body),
    onSuccess: (series) => {
      queryClient.setQueryData(queryKeys.series(series.id), series);
      return queryClient.invalidateQueries({ queryKey: queryKeys.seriesList, exact: true });
    },
  });
}

export function useUpdateSeries(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: SeriesUpdate) => updateSeries(seriesId, body),
    onSuccess: (result) => {
      queryClient.setQueryData<SeriesRead>(queryKeys.series(seriesId), result);
      void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
      // A provider change (M28) gives characters new voices, recorded as replacements.
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceReplacements(seriesId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
      return queryClient.invalidateQueries({ queryKey: queryKeys.seriesList, exact: true });
    },
  });
}

export function useDeleteSeries() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteSeries,
    onSuccess: (_result, seriesId) => {
      queryClient.setQueryData<SeriesSummary[]>(queryKeys.seriesList, (series) =>
        series?.filter((item) => item.id !== seriesId),
      );
      queryClient.removeQueries({ queryKey: queryKeys.series(seriesId) });
    },
  });
}

export function useUploadStyleImage(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => uploadStyleImage(seriesId, file),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useDeleteStyleImage(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (imageId: string) => deleteStyleImage(seriesId, imageId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useUploadLocation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (upload: LocationUpload) => uploadLocation(seriesId, upload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useSaveSceneAsLocation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { scene_id: string; name: string; description: string }) =>
      saveSceneAsLocation(seriesId, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useUpdateLocation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ locationId, body }: { locationId: string; body: LocationUpdate }) =>
      updateLocation(locationId, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useDeleteLocation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (locationId: string) => deleteLocation(locationId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) }),
  });
}

export function useCreateEpisode(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: EpisodeCreate) => createEpisode(seriesId, body),
    onSuccess: (project) => {
      queryClient.setQueryData(queryKeys.project(project.id), project);
      return queryClient.invalidateQueries({ queryKey: queryKeys.episodes(seriesId) });
    },
  });
}

// --- Series jobs --------------------------------------------------------------------------

/** Caches newly queued series jobs; seeding the active list starts polling right away. */
export function addQueuedSeriesJobs(queryClient: QueryClient, seriesId: string, queued: JobRead[]) {
  for (const job of queued) {
    queryClient.setQueryData(queryKeys.job(job.id), job);
  }
  queryClient.setQueryData<JobRead[]>(queryKeys.seriesActiveJobs(seriesId), (jobs) => [
    ...(jobs ?? []),
    ...queued,
  ]);
}

/**
 * Polls the series' active jobs (designs, voice previews) every 2 s while any is queued or
 * running. When a job finishes, the series, its design versions, and that job are refetched.
 */
export function useSeriesJobPolling(seriesId: string) {
  const queryClient = useQueryClient();
  const { data: activeJobs = NO_JOBS } = useQuery({
    queryKey: queryKeys.seriesActiveJobs(seriesId),
    queryFn: () => listActiveSeriesJobs(seriesId),
    refetchInterval: (query) => ((query.state.data?.length ?? 0) > 0 ? POLL_INTERVAL_MS : false),
  });

  const announce = useAnnounceFinishedJobs();
  const previousJobs = useRef<ReadonlyMap<string, JobRead>>(new Map());
  useEffect(() => {
    const currentIds = new Set(activeJobs.map((job) => job.id));
    const finished = [...previousJobs.current.values()].filter((job) => !currentIds.has(job.id));
    const finishedIds = finished.map((job) => job.id);
    const hasStarted = activeJobs.some((job) => !previousJobs.current.has(job.id));
    previousJobs.current = new Map(activeJobs.map((job) => [job.id, job]));
    if (hasStarted || finishedIds.length > 0) {
      // The jobs tray, the spend button, and Home see every project and series.
      void queryClient.invalidateQueries({ queryKey: queryKeys.accountActivity });
    }
    if (finishedIds.length === 0) {
      return;
    }
    announce(finished);
    for (const jobId of finishedIds) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.job(jobId) });
    }
    // Design versions and voice candidates (both under "characters"), and the stored count.
    void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
    void queryClient.invalidateQueries({ queryKey: queryKeys.voiceDesignStatus });
    void queryClient.invalidateQueries({ queryKey: queryKeys.series(seriesId) });
  }, [activeJobs, announce, seriesId, queryClient]);

  return { activeJobs, isPolling: activeJobs.length > 0 };
}

// --- Characters ---------------------------------------------------------------------------

export function useAddCharacter(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CharacterCreate) => addCharacter(seriesId, body),
    onSuccess: () => refreshSeries(queryClient, seriesId),
  });
}

/** The character plus what became stale in episodes in progress. */
export function useUpdateCharacter(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, changes }: { characterId: string; changes: CharacterUpdate }) =>
      updateCharacter(characterId, changes),
    onSuccess: (result) => {
      setCharacterInCache(queryClient, result.character);
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function useDeleteCharacter(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteCharacter,
    onSuccess: () => refreshSeries(queryClient, seriesId),
  });
}

export function useSetCharacterArchived(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, isArchived }: { characterId: string; isArchived: boolean }) =>
      setCharacterArchived(characterId, isArchived),
    onSuccess: (character) => {
      setCharacterInCache(queryClient, character);
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function useRegenerateDesign(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, view }: { characterId: string; view: CharacterView }) =>
      regenerateDesign(characterId, view),
    onSuccess: (job) => {
      addQueuedSeriesJobs(queryClient, seriesId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
      // The new version starts as `generating`, and a new main design takes the turnaround
      // and the scenes that show the character with it.
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function useGenerateTurnaround(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: generateTurnaround,
    onSuccess: (jobs) => {
      addQueuedSeriesJobs(queryClient, seriesId, jobs);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function useApproveDesign(seriesId: string) {
  const queryClient = useQueryClient();
  const seriesKey = queryKeys.series(seriesId);
  return useMutation({
    mutationFn: ({ characterId, view }: { characterId: string; view: CharacterView }) =>
      approveDesign(characterId, view),
    onMutate: async ({ characterId, view }) => {
      await queryClient.cancelQueries({ queryKey: seriesKey, exact: true });
      const previousSeries = queryClient.getQueryData<SeriesRead>(seriesKey);
      const character = previousSeries?.characters.find((item) => item.id === characterId);
      if (character) {
        setCharacterInCache(queryClient, {
          ...character,
          designs: character.designs.map((design) =>
            design.view === view ? { ...design, status: "approved" } : design,
          ),
        });
      }
      return { previousSeries };
    },
    onError: (_error, _variables, context) => {
      if (context?.previousSeries) {
        queryClient.setQueryData(seriesKey, context.previousSeries);
      }
    },
    onSuccess: (character, { characterId, view }) => {
      setCharacterInCache(queryClient, character);
      void queryClient.invalidateQueries({ queryKey: queryKeys.designVersions(characterId, view) });
      return queryClient.invalidateQueries({ queryKey: queryKeys.seriesList, exact: true });
    },
  });
}

/** Every version of one design view, loaded only while `isEnabled` (history is opened). */
export function useDesignVersions(characterId: string, view: CharacterView, isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.designVersions(characterId, view),
    queryFn: () => listDesignVersions(characterId, view),
    enabled: isEnabled,
  });
}

export function useRestoreDesignVersion(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      characterId,
      view,
      assetId,
    }: {
      characterId: string;
      view: CharacterView;
      assetId: string;
    }) => restoreDesignVersion(characterId, view, assetId),
    onSuccess: (result) => {
      setCharacterInCache(queryClient, result.character);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function usePreviewVoice(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, text }: { characterId: string; text: string | null }) =>
      previewVoice(characterId, text),
    onSuccess: (job) => addQueuedSeriesJobs(queryClient, seriesId, [job]),
  });
}

// --- Voice Design -------------------------------------------------------------------------

/** Whether Voice Design is configured, and how many designed voices Google stores. */
export function useVoiceDesignStatus() {
  return useQuery({ queryKey: queryKeys.voiceDesignStatus, queryFn: getVoiceDesignStatus });
}

/** A character's designed voices waiting for "Use this voice" or "Discard". */
export function useVoiceCandidates(characterId: string) {
  return useQuery({
    queryKey: queryKeys.voiceCandidates(characterId),
    queryFn: () => listVoiceCandidates(characterId),
  });
}

export function useDesignVoice(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, prompt }: { characterId: string; prompt: string | null }) =>
      designVoice(characterId, prompt),
    onSuccess: (job) => {
      addQueuedSeriesJobs(queryClient, seriesId, [job]);
      return queryClient.invalidateQueries({ queryKey: queryKeys.voiceDesignStatus });
    },
  });
}

/** Makes a candidate the character's voice; the result lists what went back to draft. */
export function useApplyVoiceCandidate(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, candidateId }: { characterId: string; candidateId: string }) =>
      applyVoiceCandidate(characterId, candidateId),
    onSuccess: (result, { characterId }) => {
      setCharacterInCache(queryClient, result.character);
      // Picking a voice releases the other candidates and discards the open suggestions.
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceCandidates(characterId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceSuggestions(characterId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceDesignStatus });
      return refreshSeries(queryClient, seriesId);
    },
  });
}

export function useDiscardVoiceCandidate() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, candidateId }: { characterId: string; candidateId: string }) =>
      discardVoiceCandidate(characterId, candidateId),
    onSuccess: (_result, { characterId }) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceDesignStatus });
      return queryClient.invalidateQueries({ queryKey: queryKeys.voiceCandidates(characterId) });
    },
  });
}

// --- Character from a name and voice suggestions ------------------------------------------

/**
 * Drafts a character from a name or short phrase: queues the job and waits for its draft
 * (polling the job). Nothing is created; the form is filled with the draft.
 */
export function useDraftCharacter(seriesId: string) {
  return useMutation({
    mutationFn: async (phrase: string) => {
      const queued = await draftCharacter(seriesId, phrase);
      const done = await waitForJob(queued.id);
      if (!done.character_draft) {
        throw new Error("The draft is missing from the finished job.");
      }
      return done.character_draft;
    },
  });
}

/** A character's open voice suggestions, best first. */
export function useVoiceSuggestions(characterId: string) {
  return useQuery({
    queryKey: queryKeys.voiceSuggestions(characterId),
    queryFn: () => listVoiceSuggestions(characterId),
  });
}

export function useSuggestVoices(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      characterId,
      includeDesignedVoice,
    }: {
      characterId: string;
      includeDesignedVoice: boolean;
    }) => suggestVoices(characterId, includeDesignedVoice),
    onSuccess: (job, { characterId }) => {
      addQueuedSeriesJobs(queryClient, seriesId, [job]);
      // The previous suggestions were discarded.
      return queryClient.invalidateQueries({ queryKey: queryKeys.voiceSuggestions(characterId) });
    },
  });
}

/** Makes a suggested voice the character's voice; the result lists what went back to draft. */
export function useApplyVoiceSuggestion(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, suggestionId }: { characterId: string; suggestionId: string }) =>
      applyVoiceSuggestion(characterId, suggestionId),
    onSuccess: (result, { characterId }) => {
      setCharacterInCache(queryClient, result.character);
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceSuggestions(characterId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceCandidates(characterId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.voiceDesignStatus });
      return refreshSeries(queryClient, seriesId);
    },
  });
}
