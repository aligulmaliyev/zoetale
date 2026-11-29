import type { JobRead, JobType } from "@/lib/api-client";

/** Jobs long enough that the user may have left the tab: worth a browser notification. */
export const NOTIFIED_JOB_TYPES = [
  "generate_clip",
  "render_video",
  "render_compilation",
  "export_series_zip",
  "generate_music",
] as const satisfies readonly JobType[];

export type NotifiedJobType = (typeof NOTIFIED_JOB_TYPES)[number];

export function isNotifiedJobType(jobType: JobType): jobType is NotifiedJobType {
  return (NOTIFIED_JOB_TYPES as readonly JobType[]).includes(jobType);
}

/** The kinds of finished work to announce, once each (several clips make one notification). */
export function jobTypesToAnnounce(finished: JobRead[]): NotifiedJobType[] {
  return [...new Set(finished.map((job) => job.job_type).filter(isNotifiedJobType))];
}

/** The title prefix that shows how many items wait for review: "(3) ". */
export function reviewBadge(count: number): string {
  return count > 0 ? `(${count}) ` : "";
}
