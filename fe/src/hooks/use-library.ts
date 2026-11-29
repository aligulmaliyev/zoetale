"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { addQueuedSeriesJobs, refreshSeries } from "@/hooks/use-series";
import { useLocale } from "@/i18n/locale-provider";
import {
  addCharacterFromLibrary,
  createCharacterFromPhotos,
  createLibrary,
  deleteCharacterPhoto,
  describeCharacterPhotos,
  getCharacterUsage,
  getLibrary,
  mainDesignFromPhoto,
  saveToLibrary,
  updateFromLibrary,
  uploadCharacterPhotos,
  type CharacterJobsRead,
  type LibraryLook,
  type PhotoUpload,
} from "@/lib/api-client";
import { waitForJob } from "@/lib/jobs";
import { queryKeys } from "@/lib/query-keys";

/** The language a new library speaks: the interface language's main locale. */
const LIBRARY_LANGUAGES = { en: "en-US", az: "az-AZ" } as const;

/** The signed-in user's character library (M29); `series` is null until it exists. */
export function useLibrary() {
  return useQuery({ queryKey: queryKeys.library, queryFn: getLibrary });
}

/** M34: the series copies of a library character and the narration projects casting it. */
export function useCharacterUsage(characterId: string) {
  return useQuery({
    queryKey: queryKeys.characterUsage(characterId),
    queryFn: () => getCharacterUsage(characterId),
  });
}

export function useCreateLibrary() {
  const queryClient = useQueryClient();
  const { locale } = useLocale();
  return useMutation({
    mutationFn: () => createLibrary(LIBRARY_LANGUAGES[locale]),
    onSuccess: (library) => queryClient.setQueryData(queryKeys.library, library),
  });
}

/** Caches the new jobs (so polling starts) and refetches the series and the library. */
function useCharacterJobsResult(seriesId: string) {
  const queryClient = useQueryClient();
  return (result: CharacterJobsRead) => {
    addQueuedSeriesJobs(queryClient, seriesId, result.jobs);
    void queryClient.invalidateQueries({ queryKey: queryKeys.library });
    void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
    return refreshSeries(queryClient, seriesId);
  };
}

export function useAddFromLibrary(seriesId: string) {
  const onResult = useCharacterJobsResult(seriesId);
  return useMutation({
    mutationFn: (body: { libraryCharacterId: string; look: LibraryLook; name: string | null }) =>
      addCharacterFromLibrary(seriesId, {
        library_character_id: body.libraryCharacterId,
        look: body.look,
        name: body.name,
      }),
    onSuccess: onResult,
  });
}

export function useUpdateFromLibrary(seriesId: string) {
  const onResult = useCharacterJobsResult(seriesId);
  return useMutation({
    mutationFn: ({ characterId, look }: { characterId: string; look: LibraryLook }) =>
      updateFromLibrary(characterId, look),
    onSuccess: onResult,
  });
}

export function useSaveToLibrary() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, name }: { characterId: string; name: string | null }) =>
      saveToLibrary(characterId, name),
    onSuccess: (copy) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.series(copy.series_id) });
      return queryClient.invalidateQueries({ queryKey: queryKeys.library });
    },
  });
}

export function useCreateFromPhotos(seriesId: string) {
  const onResult = useCharacterJobsResult(seriesId);
  return useMutation({
    mutationFn: ({ name, upload }: { name: string; upload: PhotoUpload }) =>
      createCharacterFromPhotos(seriesId, name, upload),
    onSuccess: onResult,
  });
}

export function useUploadPhotos(seriesId: string) {
  const onResult = useCharacterJobsResult(seriesId);
  return useMutation({
    mutationFn: ({ characterId, upload }: { characterId: string; upload: PhotoUpload }) =>
      uploadCharacterPhotos(characterId, upload),
    onSuccess: onResult,
  });
}

export function useDeletePhoto(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, photoId }: { characterId: string; photoId: string }) =>
      deleteCharacterPhoto(characterId, photoId),
    onSuccess: () => refreshSeries(queryClient, seriesId),
  });
}

/** "Describe again": waits for the description and returns it (nothing is changed). */
export function useDescribePhotos(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (characterId: string) => {
      const queued = await describeCharacterPhotos(characterId);
      addQueuedSeriesJobs(queryClient, seriesId, [queued]);
      const done = await waitForJob(queued.id);
      if (!done.character_draft) {
        throw new Error("The description is missing from the finished job.");
      }
      return done.character_draft;
    },
    onSettled: () => refreshSeries(queryClient, seriesId),
  });
}

export function useMainDesignFromPhoto(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ characterId, photoId }: { characterId: string; photoId: string }) =>
      mainDesignFromPhoto(characterId, photoId),
    onSuccess: (job) => {
      addQueuedSeriesJobs(queryClient, seriesId, [job]);
      void queryClient.invalidateQueries({ queryKey: queryKeys.allDesignVersions });
      return refreshSeries(queryClient, seriesId);
    },
  });
}
