"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { addActiveSeriesJob } from "@/hooks/use-export";
import { addQueuedJobs, refreshProject } from "@/hooks/use-project";
import { refreshSeries } from "@/hooks/use-series";
import {
  approveMusicTrack,
  deleteMusicTrack,
  generateMusic,
  getMusicLibrary,
  uploadMusic,
  type JobRead,
  type MusicGenerateRequest,
  type MusicOwner,
  type MusicRole,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** A queued music job joins its owner's active jobs, so finishing it refetches the library. */
function trackJob(queryClient: QueryClient, owner: MusicOwner, job: JobRead) {
  if (owner.kind === "series") {
    addActiveSeriesJob(queryClient, owner.id, job);
  } else {
    addQueuedJobs(queryClient, owner.id, [job]);
  }
}

/** A library's tracks and the price of a generation: a series' or a narration project's;
 * under its owner's key, so a finished job (an upload check, a generation) refetches it. */
export function useMusicLibrary(owner: MusicOwner, { enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: queryKeys.musicLibrary(owner),
    queryFn: () => getMusicLibrary(owner),
    enabled,
  });
}

export function useUploadMusic(owner: MusicOwner) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (upload: {
      file: File;
      role: MusicRole;
      title: string;
      rightsConfirmed: boolean;
    }) => uploadMusic(owner, upload),
    onSuccess: (job) => {
      trackJob(queryClient, owner, job);
      return queryClient.invalidateQueries({ queryKey: queryKeys.musicLibrary(owner) });
    },
  });
}

export function useGenerateMusic(owner: MusicOwner) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: MusicGenerateRequest) => generateMusic(owner, body),
    onSuccess: (job) => {
      trackJob(queryClient, owner, job);
      void queryClient.invalidateQueries({
        queryKey:
          owner.kind === "series"
            ? queryKeys.seriesSpending(owner.id)
            : queryKeys.projectSpending(owner.id),
      });
      return queryClient.invalidateQueries({ queryKey: queryKeys.musicLibrary(owner) });
    },
    onError: () => queryClient.invalidateQueries({ queryKey: queryKeys.musicLibrary(owner) }),
  });
}

export function useApproveMusicTrack(owner: MusicOwner) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: approveMusicTrack,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.musicLibrary(owner) }),
  });
}

export function useDeleteMusicTrack(owner: MusicOwner) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteMusicTrack,
    onSuccess: () => {
      void (owner.kind === "series"
        ? refreshSeries(queryClient, owner.id)
        : refreshProject(queryClient, owner.id));
      return queryClient.invalidateQueries({ queryKey: queryKeys.musicLibrary(owner) });
    },
  });
}
