import type { CompilationRead, JobRead, ProjectSummary } from "@/lib/api-client";

/** Mirrors the backend: series ZIPs are deleted after this many hours (EXPORT_MAX_AGE_HOURS). */
export const EXPORT_MAX_AGE_HOURS = 24;

/** An episode with its number in the series (its place among all episodes, oldest first). */
export interface NumberedEpisode {
  number: number;
  episode: ProjectSummary;
}

/** Every episode numbered by creation order (the list may come in any order). */
export function numberEpisodes(episodes: ProjectSummary[]): NumberedEpisode[] {
  return [...episodes]
    .sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
    .map((episode, index) => ({ number: index + 1, episode }));
}

export function completedEpisodes(episodes: ProjectSummary[]): NumberedEpisode[] {
  return numberEpisodes(episodes).filter(({ episode }) => episode.stage === "completed");
}

/** `items` with the item at `from` moved to `to` (unchanged when either is out of range). */
export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) {
    return [...items];
  }
  const moved = [...items];
  const [item] = moved.splice(from, 1);
  moved.splice(to, 0, item as T);
  return moved;
}

/** The newest ZIP export job (any status), or null. `jobs` are newest first. */
export function latestZipJob(jobs: JobRead[]): JobRead | null {
  return jobs.find((job) => job.job_type === "export_series_zip") ?? null;
}

/** Whether a succeeded ZIP is still kept on the server (`now` in ms since the epoch). */
export function isZipAvailable(job: JobRead, now: number): boolean {
  if (job.status !== "succeeded" || job.finished_at === null) {
    return false;
  }
  return now - Date.parse(job.finished_at) < EXPORT_MAX_AGE_HOURS * 3600 * 1000;
}

/** The active job rendering the compilation's current version, or null. */
export function compilationRenderJob(
  compilation: CompilationRead,
  activeJobs: JobRead[],
): JobRead | null {
  const renderId = compilation.current_render?.id;
  return (
    activeJobs.find((job) => job.job_type === "render_compilation" && job.target_id === renderId) ??
    null
  );
}

/** "12.4 MB" style size of a file. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

/** Whether two id lists hold the same ids in the same order. */
export function isSameOrder(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}
