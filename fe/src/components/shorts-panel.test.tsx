import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { ShortsPanel } from "./shorts-panel";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ShortsPanel", () => {
  it("makes a vertical short of the chosen scenes", async () => {
    const project = makeProject({
      scenes: [
        makeScene({ id: "scene-1", narration: "Rivers carry salt." }),
        makeScene({ id: "scene-2", position: 1, narration: "The sea keeps it." }),
      ],
    });
    const api = mockApi({
      [`GET /projects/${PROJECT_ID}/shorts`]: () => ({ shorts: [] }),
      [`POST /projects/${PROJECT_ID}/shorts`]: () => ({
        id: "job-1",
        job_type: "render_short",
        status: "queued",
        project_id: PROJECT_ID,
        series_id: null,
        target_id: "short-1",
      }),
      [`GET /projects/${PROJECT_ID}/jobs?status=active`]: () => ({ jobs: [] }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ShortsPanel project={project} />
      </QueryClientProvider>,
    );

    const make = screen.getByRole("button", { name: "Make short (free)" });
    expect(make).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: /Scene 2/ }));
    fireEvent.click(screen.getByRole("radio", { name: "Crop to the centre" }));
    fireEvent.click(screen.getByRole("button", { name: "Make short of 1 scene (free)" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `/projects/${PROJECT_ID}/shorts`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `/projects/${PROJECT_ID}/shorts`)[0]?.body).toEqual({
      scene_ids: ["scene-2"],
      framing: "crop",
      has_captions: true,
    });
  });
});
