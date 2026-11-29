import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { JobRead } from "@/lib/api-client";

import { GenerationActivity } from "./generation-activity";

function job(overrides: Partial<JobRead> = {}): JobRead {
  return {
    id: "job-1",
    job_type: "generate_script",
    status: "running",
    project_id: "project-1",
    series_id: null,
    target_id: null,
    attempts: 1,
    payload: {},
    result: null,
    error_message: null,
    started_at: "2026-10-03T10:00:00Z",
    finished_at: null,
    run_after: "2026-10-03T10:00:00Z",
    progress_percent: 42,
    created_at: "2026-10-03T10:00:00Z",
    updated_at: "2026-10-03T10:00:00Z",
    ...overrides,
  };
}

describe("GenerationActivity", () => {
  it("stays hidden when there are no active jobs", () => {
    render(<GenerationActivity jobs={[]} />);
    expect(screen.queryByText("Generation activity")).not.toBeInTheDocument();
  });

  it("shows the translated job type, status, and progress", () => {
    render(<GenerationActivity jobs={[job()]} />);
    expect(screen.getByText("Generation activity")).toBeInTheDocument();
    expect(screen.getByText("Writing script")).toBeInTheDocument();
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(
      screen.getByText("You can leave this page; the work continues in the background."),
    ).toBeInTheDocument();
  });

  it("labels queued jobs as waiting to start", () => {
    render(<GenerationActivity jobs={[job({ status: "queued", progress_percent: null })]} />);
    expect(screen.getByText("Queued")).toBeInTheDocument();
    expect(screen.getByText("Waiting to start…")).toBeInTheDocument();
  });
});
