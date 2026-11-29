import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeProject, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { ProjectMusic, ProjectMusicPage } from "./project-music";

afterEach(() => {
  vi.unstubAllGlobals();
});

const music = {
  music_mode: "off" as const,
  music_intro_track_id: null,
  music_bed_track_id: null,
  music_outro_track_id: null,
  playing_intro_track_id: null,
  playing_bed_track_id: null,
  playing_outro_track_id: null,
};

const library = {
  tracks: [],
  generation: { is_available: true, unavailable_reason: null, model: "lyria", price_usd: 0 },
  max_upload_bytes: 1000000,
  intro_max_seconds: 15,
};

describe("ProjectMusic", () => {
  it("offers a narration project no series music, and links to its Music page", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectMusic project={makeProject({ stage: "render" })} music={music} isDisabled={false} />
      </QueryClientProvider>,
    );

    expect(screen.queryByLabelText("The series' music")).not.toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(2);
    expect(
      screen.getByRole("link", { name: "Upload or generate tracks on the Music page" }),
    ).toHaveAttribute("href", `/app/projects/${PROJECT_ID}/music`);
  });

  it("shows the project's own library on its Music page", async () => {
    mockApi({
      [`GET /projects/${PROJECT_ID}`]: () => makeProject({ stage: "render", music }),
      [`GET /projects/${PROJECT_ID}/music`]: () => library,
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectMusicPage projectId={PROJECT_ID} />
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: "This video's music" })).toBeInTheDocument();
  });
});
