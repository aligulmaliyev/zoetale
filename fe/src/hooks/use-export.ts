"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import {
  approveCompilationRender,
  createCompilation,
  deleteCompilation,
  exportSeriesZip,
  listCompilations,
  listSeriesJobs,
  renderCompilation,
  updateCompilation,
  type CompilationCreate,
  type CompilationRead,
  type CompilationUpdate,
  type JobRead,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

const NO_COMPILATIONS: CompilationRead[] = [];

/** Compilations of a series; under the series key, so a finished series job refetches them. */
export function useCompilations(seriesId: string) {
  const query = useQuery({
    queryKey: queryKeys.compilations(seriesId),
    queryFn: () => listCompilations(seriesId),
  });
  return { ...query, compilations: query.data ?? NO_COMPILATIONS };
}

/** Recent series jobs (newest first): the last ZIP export and its result. */
export function useSeriesJobs(seriesId: string) {
  return useQuery({
    queryKey: queryKeys.seriesJobs(seriesId),
    queryFn: () => listSeriesJobs(seriesId),
  });
}

/** Seeds the active series jobs, so `useSeriesJobPolling` starts polling right away. */
export function addActiveSeriesJob(queryClient: QueryClient, seriesId: string, job: JobRead) {
  queryClient.setQueryData(queryKeys.job(job.id), job);
  queryClient.setQueryData<JobRead[]>(queryKeys.seriesActiveJobs(seriesId), (jobs) => [
    ...(jobs ?? []),
    job,
  ]);
  queryClient.setQueryData<JobRead[]>(queryKeys.seriesJobs(seriesId), (jobs) => [
    job,
    ...(jobs ?? []),
  ]);
}

function setCompilation(queryClient: QueryClient, compilation: CompilationRead) {
  queryClient.setQueryData<CompilationRead[]>(
    queryKeys.compilations(compilation.series_id),
    (items) => items?.map((item) => (item.id === compilation.id ? compilation : item)),
  );
}

export function useExportZip(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => exportSeriesZip(seriesId),
    onSuccess: (job) => addActiveSeriesJob(queryClient, seriesId, job),
  });
}

export function useCreateCompilation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CompilationCreate) => createCompilation(seriesId, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.compilations(seriesId) }),
  });
}

/** The compilation plus what the change made stale (its render). */
export function useUpdateCompilation(compilationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CompilationUpdate) => updateCompilation(compilationId, body),
    onSuccess: (result) => setCompilation(queryClient, result.compilation),
  });
}

export function useDeleteCompilation(seriesId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteCompilation,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.compilations(seriesId) }),
  });
}

export function useRenderCompilation(seriesId: string, compilationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => renderCompilation(compilationId),
    onSuccess: (job) => {
      addActiveSeriesJob(queryClient, seriesId, job);
      // The new version starts as `generating`; show it without waiting for the job.
      return queryClient.invalidateQueries({ queryKey: queryKeys.compilations(seriesId) });
    },
  });
}

/** Optimistic, then reconciled with the server's compilation. */
export function useApproveCompilationRender(seriesId: string, compilationId: string) {
  const queryClient = useQueryClient();
  const key = queryKeys.compilations(seriesId);
  return useMutation({
    mutationFn: () => approveCompilationRender(compilationId),
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: key, exact: true });
      const previous = queryClient.getQueryData<CompilationRead[]>(key);
      queryClient.setQueryData<CompilationRead[]>(key, (items) =>
        items?.map((item) =>
          item.id === compilationId && item.current_render
            ? { ...item, current_render: { ...item.current_render, status: "approved" } }
            : item,
        ),
      );
      return { previous };
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) {
        queryClient.setQueryData(key, context.previous);
      }
    },
    onSuccess: (compilation) => setCompilation(queryClient, compilation),
  });
}
