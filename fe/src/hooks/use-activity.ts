"use client";

import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { useProjects } from "@/hooks/use-project";
import { useSeriesList } from "@/hooks/use-series";
import {
  getAccountOverview,
  getAccountSpending,
  getRegenerations,
  listAccountEvents,
  listAccountJobs,
  listEpisodes,
  type AccountEventRead,
  type AccountJobRead,
  type ProjectSummary,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

const EPISODES_STALE_MS = 60_000;

/** M41: a home section's failed load, while it has nothing to show (null otherwise). */
export interface SectionLoadError {
  error: unknown;
  retry: () => void;
  isRetrying: boolean;
}

function sectionError(query: {
  error: unknown;
  data: unknown;
  refetch: () => unknown;
  isFetching: boolean;
}): SectionLoadError | null {
  if (query.error === null || query.data !== undefined) {
    return null;
  }
  return { error: query.error, retry: () => void query.refetch(), isRetrying: query.isFetching };
}

/** Narration projects and every series' episodes together (the API lists them apart), with
 * each episode's number in its series (by creation, as in exports). */
export function useAllProjects(): {
  projects: ProjectSummary[];
  seriesTitles: Map<string, string>;
  episodeNumbers: Map<string, number>;
  isPending: boolean;
  loadError: SectionLoadError | null;
} {
  const projectsQuery = useProjects();
  const seriesQuery = useSeriesList();
  const series = seriesQuery.data ?? [];
  const episodeQueries = useQueries({
    queries: series.map((item) => ({
      queryKey: queryKeys.episodes(item.id),
      queryFn: () => listEpisodes(item.id),
      staleTime: EPISODES_STALE_MS,
    })),
  });
  const episodeNumbers = new Map<string, number>();
  for (const query of episodeQueries) {
    [...(query.data ?? [])]
      .sort((a, b) => a.created_at.localeCompare(b.created_at))
      .forEach((episode, index) => episodeNumbers.set(episode.id, index + 1));
  }
  return {
    projects: [
      ...(projectsQuery.data ?? []),
      ...episodeQueries.flatMap((query) => query.data ?? []),
    ],
    seriesTitles: new Map(series.map((item) => [item.id, item.title])),
    episodeNumbers,
    isPending:
      projectsQuery.isPending ||
      seriesQuery.isPending ||
      episodeQueries.some((query) => query.isPending),
    loadError: sectionError(projectsQuery) ?? sectionError(seriesQuery),
  };
}

/** While a job of the user is queued or running the tray polls this often (CLAUDE.md §9);
 * otherwise only now and then, and only while the tab is visible (TanStack Query's default). */
const BUSY_POLL_MS = 2000;
const IDLE_POLL_MS = 30_000;
const NO_JOBS: AccountJobRead[] = [];
const NO_EVENTS: AccountEventRead[] = [];
export const SPENDING_MONTHS = 6;
const EVENT_LIMIT = 40;

/**
 * Every queued or running job of the user (any project, series, or account), oldest first,
 * and the last ones that finished. When one leaves the active list, what it may have
 * changed account-wide (recent jobs, counts, events, spending) is refetched.
 */
export function useAccountJobs(): {
  active: AccountJobRead[];
  recent: AccountJobRead[];
  isPending: boolean;
  loadError: SectionLoadError | null;
} {
  const queryClient = useQueryClient();
  const active = useActiveAccountJobs();
  const recent = useQuery({
    queryKey: queryKeys.accountJobs("recent"),
    queryFn: () => listAccountJobs("recent"),
    refetchInterval: IDLE_POLL_MS,
  });
  const jobs = active.data ?? NO_JOBS;

  const previousIds = useRef<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const currentIds = new Set(jobs.map((job) => job.id));
    const hasFinished = [...previousIds.current].some((id) => !currentIds.has(id));
    previousIds.current = currentIds;
    if (hasFinished) {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.accountActivity,
        predicate: (query) => query.queryKey[2] !== "jobs" || query.queryKey[3] !== "active",
      });
    }
  }, [jobs, queryClient]);

  return {
    active: jobs,
    recent: recent.data ?? NO_JOBS,
    isPending: active.isPending,
    loadError: sectionError(active),
  };
}

/** The user's queued and running jobs alone (the query `useAccountJobs` polls; reading it
 * here adds no request and none of its refetches). */
export function useActiveAccountJobs() {
  return useQuery({
    queryKey: queryKeys.accountJobs("active"),
    queryFn: () => listAccountJobs("active"),
    refetchInterval: (query) => ((query.state.data?.length ?? 0) > 0 ? BUSY_POLL_MS : IDLE_POLL_MS),
  });
}

/** What the user's paid generations cost per calendar month (UTC), the current one last. */
export function useAccountSpending() {
  return useQuery({
    queryKey: queryKeys.accountSpending(SPENDING_MONTHS),
    queryFn: () => getAccountSpending(SPENDING_MONTHS),
    refetchInterval: IDLE_POLL_MS,
  });
}

/** M33: regenerations by reason; read only while the spend popover is open. */
export function useRegenerations(isEnabled: boolean) {
  return useQuery({
    queryKey: queryKeys.regenerations,
    queryFn: getRegenerations,
    enabled: isEnabled,
  });
}

/** Review / stale / failed / running over the user's work in progress, also per project. */
export function useAccountOverview() {
  return useQuery({
    queryKey: queryKeys.accountOverview,
    queryFn: getAccountOverview,
    refetchInterval: IDLE_POLL_MS,
  });
}

/** The user's latest finished jobs and voice replacements, newest first. */
export function useAccountEvents(): {
  events: AccountEventRead[];
  isPending: boolean;
  loadError: SectionLoadError | null;
} {
  const query = useQuery({
    queryKey: queryKeys.accountEvents(EVENT_LIMIT),
    queryFn: () => listAccountEvents(EVENT_LIMIT),
    refetchInterval: IDLE_POLL_MS,
  });
  return {
    events: query.data ?? NO_EVENTS,
    isPending: query.isPending,
    loadError: sectionError(query),
  };
}
