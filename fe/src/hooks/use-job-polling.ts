"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useAnnounceFinishedJobs } from "@/hooks/use-job-notifications";
import { getJob, listActiveJobs, type JobRead } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { refreshProject } from "@/hooks/use-project";

const POLL_INTERVAL_MS = 2000;

const NO_JOBS: JobRead[] = [];

/**
 * Polls the project's active jobs every 2 s while any is queued or running, and stops when
 * none is. When a job leaves the active list, the project, that job, and what depends on
 * the project's jobs outside it (image versions, clip sound offers, the publish kit) are
 * refetched.
 */
export function useJobPolling(projectId: string) {
  const queryClient = useQueryClient();
  const { data: activeJobs = NO_JOBS } = useQuery({
    queryKey: queryKeys.activeJobs(projectId),
    queryFn: () => listActiveJobs(projectId),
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
    void queryClient.invalidateQueries({ queryKey: queryKeys.allImageVersions });
    // A clip's sound offer depends on its scene's sound description, which the motion prompt
    // job writes ("Rewrite"), and on the clip, which a clip job changes.
    void queryClient.invalidateQueries({ queryKey: queryKeys.allClipSounds });
    // Work whose result is not part of the project: the publish kit and shorts.
    void queryClient.invalidateQueries({ queryKey: queryKeys.publishKit(projectId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.shorts(projectId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.scriptOutline(projectId) });
    void refreshProject(queryClient, projectId);
  }, [activeJobs, announce, projectId, queryClient]);

  return { activeJobs, isPolling: activeJobs.length > 0 };
}

/** One job, refetched by `useJobPolling` when it finishes (no polling of its own). */
export function useJob(jobId: string | null) {
  return useQuery({
    queryKey: queryKeys.job(jobId ?? ""),
    queryFn: () => getJob(jobId ?? ""),
    enabled: jobId !== null,
    staleTime: Infinity,
  });
}
