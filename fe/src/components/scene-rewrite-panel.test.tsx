import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeScene } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { SceneRewritePanel } from "./scene-rewrite-panel";

afterEach(() => {
  vi.unstubAllGlobals();
});

const job = {
  id: "job-1",
  job_type: "rewrite_scene",
  project_id: "p",
  series_id: null,
  target_id: "scene-1",
  attempts: 1,
  payload: {},
  error_message: null,
  started_at: null,
  finished_at: null,
  run_after: "2026-10-04T10:00:00Z",
  progress_percent: null,
  created_at: "2026-10-04T10:00:00Z",
  updated_at: "2026-10-04T10:00:00Z",
};

describe("SceneRewritePanel", () => {
  it("shows the suggestion beside the text and applies it only when asked", async () => {
    const api = mockApi({
      "POST /scenes/scene-1/rewrite": () => ({ ...job, status: "queued", result: null }),
      "GET /jobs/job-1": () => ({
        ...job,
        status: "succeeded",
        result: {},
        scene_rewrite: { narration: "Short.", lines: [], image_prompt: "A sea." },
      }),
    });
    const onApply = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SceneRewritePanel
          scene={makeScene({ id: "scene-1", narration: "A long text.", image_prompt: "A sea." })}
          isDisabled={false}
          onApply={onApply}
        />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Rewrite with AI" }));
    fireEvent.click(screen.getByRole("button", { name: "Shorter" }));

    expect(await screen.findByText("Short.")).toBeInTheDocument();
    expect(api.callsTo("POST", "/scenes/scene-1/rewrite")[0].body).toEqual({
      instruction: "Shorter",
    });
    expect(onApply).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Use this text" }));
    expect(onApply).toHaveBeenCalledWith({
      narration: "Short.",
      lines: [],
      image_prompt: "A sea.",
    });
  });
});
