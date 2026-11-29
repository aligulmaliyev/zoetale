import { getJob, type JobRead } from "@/lib/api-client";

export const JOB_POLL_INTERVAL_MS = 2000;

/** The job failed on the server; `message` is its error message. */
export class JobFailedError extends Error {
  constructor(readonly job: JobRead) {
    super(job.error_message ?? "The job failed.");
    this.name = "JobFailedError";
  }
}

/**
 * Polls a job until it succeeds (resolves with it) or fails (rejects with `JobFailedError`).
 * For short jobs whose result a form waits for, on pages without job polling.
 */
export async function waitForJob(
  jobId: string,
  { intervalMs = JOB_POLL_INTERVAL_MS }: { intervalMs?: number } = {},
): Promise<JobRead> {
  for (;;) {
    const job = await getJob(jobId);
    if (job.status === "succeeded") {
      return job;
    }
    if (job.status === "failed") {
      throw new JobFailedError(job);
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}
