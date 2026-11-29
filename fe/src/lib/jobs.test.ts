import { afterEach, describe, expect, it, vi } from "vitest";

import type { JobRead } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";

import { JobFailedError, waitForJob } from "./jobs";

afterEach(() => {
  vi.unstubAllGlobals();
});

function job(status: JobRead["status"], errorMessage: string | null = null): Partial<JobRead> {
  return { id: "job-1", status, error_message: errorMessage };
}

describe("waitForJob", () => {
  it("polls until the job succeeds", async () => {
    const answers = [job("queued"), job("running"), job("succeeded")];
    const api = mockApi({ "GET /jobs/job-1": () => answers.shift() });

    const done = await waitForJob("job-1", { intervalMs: 1 });

    expect(done.status).toBe("succeeded");
    expect(api.callsTo("GET", "/jobs/job-1")).toHaveLength(3);
  });

  it("rejects with the server's message when the job fails", async () => {
    mockApi({ "GET /jobs/job-1": () => job("failed", "Gemini is down.") });

    await expect(waitForJob("job-1", { intervalMs: 1 })).rejects.toEqual(
      expect.objectContaining({ name: "JobFailedError", message: "Gemini is down." }),
    );
    await expect(waitForJob("job-1", { intervalMs: 1 })).rejects.toBeInstanceOf(JobFailedError);
  });
});
