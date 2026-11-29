import { describe, expect, it } from "vitest";

import type { CompilationRead, JobRead, ProjectSummary } from "@/lib/api-client";

import {
  compilationRenderJob,
  completedEpisodes,
  formatBytes,
  isSameOrder,
  isZipAvailable,
  latestZipJob,
  moveItem,
  numberEpisodes,
} from "./export";

function episode(id: string, createdAt: string, stage: ProjectSummary["stage"]): ProjectSummary {
  return {
    id,
    title: `Episode ${id}`,
    topic: "",
    format: "cartoon",
    series_id: "series",
    stage,
    aspect_ratio: "16:9",
    scene_count: 3,
    thumbnail_url: null,
    review_count: 0,
    created_at: createdAt,
    updated_at: createdAt,
  };
}

function job(overrides: Partial<JobRead>): JobRead {
  return {
    id: "job",
    job_type: "export_series_zip",
    status: "succeeded",
    project_id: null,
    series_id: "series",
    target_id: null,
    attempts: 1,
    payload: {},
    result: null,
    error_message: null,
    started_at: null,
    finished_at: "2026-09-30T10:00:00Z",
    run_after: "2026-09-30T10:00:00Z",
    progress_percent: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
    ...overrides,
  };
}

describe("episode numbers", () => {
  const episodes = [
    episode("c", "2026-09-03T00:00:00Z", "completed"),
    episode("a", "2026-09-01T00:00:00Z", "completed"),
    episode("b", "2026-09-02T00:00:00Z", "script"),
  ];

  it("numbers episodes by creation order", () => {
    expect(numberEpisodes(episodes).map(({ number, episode }) => [number, episode.id])).toEqual([
      [1, "a"],
      [2, "b"],
      [3, "c"],
    ]);
  });

  it("keeps only completed episodes, with their series numbers", () => {
    expect(completedEpisodes(episodes).map(({ number }) => number)).toEqual([1, 3]);
  });
});

describe("moveItem", () => {
  it("moves an item up or down", () => {
    expect(moveItem(["a", "b", "c"], 2, 0)).toEqual(["c", "a", "b"]);
    expect(moveItem(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
  });

  it("ignores moves out of range", () => {
    expect(moveItem(["a", "b"], 0, 2)).toEqual(["a", "b"]);
    expect(moveItem(["a", "b"], -1, 0)).toEqual(["a", "b"]);
  });
});

describe("ZIP exports", () => {
  it("finds the newest ZIP job", () => {
    const jobs = [job({ id: "x", job_type: "render_compilation" }), job({ id: "zip" })];
    expect(latestZipJob(jobs)?.id).toBe("zip");
    expect(latestZipJob([])).toBeNull();
  });

  it("is available for 24 hours after it succeeded", () => {
    const finished = Date.parse("2026-09-30T10:00:00Z");
    expect(isZipAvailable(job({}), finished + 23 * 3600 * 1000)).toBe(true);
    expect(isZipAvailable(job({}), finished + 24 * 3600 * 1000)).toBe(false);
    expect(isZipAvailable(job({ status: "running" }), finished)).toBe(false);
  });

  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(25 * 1024 * 1024)).toBe("25 MB");
  });
});

describe("compilationRenderJob", () => {
  it("is the active job of the current render version", () => {
    const compilation = { current_render: { id: "r2" } } as CompilationRead;
    const jobs = [
      job({ id: "old", job_type: "render_compilation", target_id: "r1", status: "running" }),
      job({ id: "now", job_type: "render_compilation", target_id: "r2", status: "queued" }),
    ];
    expect(compilationRenderJob(compilation, jobs)?.id).toBe("now");
    expect(compilationRenderJob({ current_render: null } as CompilationRead, jobs)).toBeNull();
  });
});

describe("isSameOrder", () => {
  it("compares ids in order", () => {
    expect(isSameOrder(["a", "b"], ["a", "b"])).toBe(true);
    expect(isSameOrder(["a", "b"], ["b", "a"])).toBe(false);
  });
});
