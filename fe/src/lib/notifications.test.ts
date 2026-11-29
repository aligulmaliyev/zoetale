import { describe, expect, it } from "vitest";

import type { JobRead, JobType } from "@/lib/api-client";

import { jobTypesToAnnounce, reviewBadge } from "./notifications";

function job(jobType: JobType, id: string): JobRead {
  return { id, job_type: jobType } as JobRead;
}

describe("jobTypesToAnnounce", () => {
  it("announces long work once per kind and skips quick jobs", () => {
    expect(
      jobTypesToAnnounce([
        job("generate_clip", "1"),
        job("generate_clip", "2"),
        job("generate_image", "3"),
        job("render_video", "4"),
      ]),
    ).toEqual(["generate_clip", "render_video"]);
  });
});

describe("reviewBadge", () => {
  it("prefixes the waiting count, and nothing when none waits", () => {
    expect(reviewBadge(3)).toBe("(3) ");
    expect(reviewBadge(0)).toBe("");
  });
});
