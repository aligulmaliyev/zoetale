import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SceneRead } from "@/lib/api-client";
import { makeAudio, makeClip, makeImage, makeProject, makeScene } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { ProjectTimeline } from "./project-timeline";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderWithQuery(element: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
}

/** A scene ready to play: an approved voiceover (4.7 s, so a 5 s scene) and a finished clip. */
function playableScene(index: number, overrides: Partial<SceneRead> = {}): SceneRead {
  const id = `scene-${index + 1}`;
  return makeScene({
    id,
    position: index,
    current_audio: makeAudio({
      id: `audio-${index + 1}`,
      scene_id: id,
      status: "approved",
      duration_ms: 4700,
    }),
    current_clip: makeClip({ id: `clip-${index + 1}`, scene_id: id, status: "approved" }),
    ...overrides,
  });
}

describe("ProjectTimeline", () => {
  it("stays hidden until a project has scenes", () => {
    render(<ProjectTimeline project={makeProject()} />);
    expect(screen.queryByText("Timeline preview")).not.toBeInTheDocument();
  });

  it("opens a scene's preview from the film strip and switches between scenes", () => {
    const project = makeProject({
      stage: "animation",
      scenes: [
        makeScene({
          id: "scene-1",
          position: 0,
          current_clip: makeClip({ id: "clip-1", scene_id: "scene-1", status: "approved" }),
        }),
        makeScene({
          id: "scene-2",
          position: 1,
          current_image: makeImage({ id: "image-2", scene_id: "scene-2", status: "approved" }),
        }),
      ],
    });

    render(<ProjectTimeline project={project} />);

    expect(screen.queryByRole("heading", { name: "Scene 1" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Select scene 1" }));
    expect(screen.getByRole("heading", { name: "Scene 1" })).toBeInTheDocument();
    expect(screen.getByLabelText("Scene 1 clip, version 1")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Select scene 2" }));

    expect(screen.getByRole("heading", { name: "Scene 2" })).toBeInTheDocument();
    expect(screen.getByAltText("Scene 2 image, version 1")).toBeInTheDocument();
  });

  it("plays a scene with its voiceover and kept ambience, then the next scene", async () => {
    const play = vi.fn<() => Promise<void>>().mockResolvedValue(undefined);
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
    mockApi({
      "GET /audio-mix": () => ({
        ambient_level_db: -18,
        ambient_duck_db: -10,
        ambient_duck_ramp_ms: 150,
      }),
    });
    const first = playableScene(0);
    first.current_clip = {
      ...first.current_clip!,
      ambience_url: "/assets/clips/clip-1/file?v=1&kind=ambience",
    };
    const project = makeProject({
      stage: "animation",
      ambient_mode: "keep",
      scenes: [first, playableScene(1)],
    });

    const { container } = renderWithQuery(<ProjectTimeline project={project} />);
    fireEvent.click(screen.getByRole("button", { name: "Select scene 1" }));

    const video = screen.getByLabelText("Scene 1 clip, version 1");
    expect(video).toHaveProperty("muted", true);
    expect(container.querySelector('audio[src$="/assets/audio/audio-1/file?v=1"]')).not.toBeNull();
    await waitFor(() =>
      expect(
        container.querySelector('audio[src$="/assets/clips/clip-1/file?v=1&kind=ambience"]'),
      ).not.toBeNull(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    expect(play).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();

    // The scene ends: the next one is selected and plays on.
    const callsBefore = play.mock.calls.length;
    fireEvent(video, new Event("ended"));
    expect(await screen.findByRole("heading", { name: "Scene 2" })).toBeInTheDocument();
    expect(screen.getByLabelText("Scene 2 clip, version 1")).toBeInTheDocument();
    expect(container.querySelector('audio[src$="/assets/audio/audio-2/file?v=1"]')).not.toBeNull();
    await waitFor(() => expect(play.mock.calls.length).toBeGreaterThan(callsBefore));
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });
});
