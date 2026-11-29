import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import type { ContentStatus, SceneRead } from "@/lib/api-client";
import { makeAudio, makeScene } from "@/test/fixtures";

import { PlayAllPlayer } from "./play-all-player";

const API = "http://api.test/api/v1";

function scene(number: number, status: ContentStatus | null): SceneRead {
  const id = `scene-${number}`;
  return makeScene({
    id,
    current_audio:
      status === null
        ? null
        : makeAudio({
            id: `audio-${number}`,
            scene_id: id,
            status,
            duration_ms: 30_000,
            file_url: status === "generating" ? null : `/assets/audio/audio-${number}/file?v=1`,
          }),
  });
}

/** Scene 1 approved, 2 without audio, 3 in review, 4 generating, 5 approved. */
const SCENES = [
  scene(1, "approved"),
  scene(2, null),
  scene(3, "pending_approval"),
  scene(4, "generating"),
  scene(5, "approved"),
];

let play: Mock<() => Promise<void>>;
let pause: Mock<() => void>;

function renderPlayer(scenes = SCENES) {
  const onPlayingSceneChange = vi.fn();
  const view = render(
    <PlayAllPlayer scenes={scenes} onPlayingSceneChange={onPlayingSceneChange} />,
  );
  return { onPlayingSceneChange, ...view };
}

function audioElement() {
  return screen.getByTestId("play-all-audio") as HTMLAudioElement;
}

function lastPlayingScene(onPlayingSceneChange: Mock) {
  return onPlayingSceneChange.mock.lastCall?.[0] as string | null;
}

beforeEach(() => {
  play = vi.fn<() => Promise<void>>().mockResolvedValue(undefined);
  pause = vi.fn<() => void>();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(pause);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PlayAllPlayer", () => {
  it("shows the total duration of what it will play", () => {
    renderPlayer();

    // Scenes 1, 3, and 5: 3 × 30 s.
    expect(screen.getByText(/Total 1:30/)).toHaveTextContent("3 of 5 scenes have audio");
  });

  it("plays reviewable audio scene by scene, skipping scenes without audio", () => {
    const { onPlayingSceneChange } = renderPlayer();

    fireEvent.click(screen.getByRole("button", { name: "Play all" }));
    expect(audioElement().src).toBe(`${API}/assets/audio/audio-1/file?v=1`);
    expect(play).toHaveBeenCalledTimes(1);
    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-1");
    expect(screen.getByRole("status")).toHaveTextContent("Scene 1 · 1 of 3");
    expect(screen.getByRole("status")).toHaveTextContent("Approved");

    fireEvent.ended(audioElement());
    expect(audioElement().src).toBe(`${API}/assets/audio/audio-3/file?v=1`);
    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-3");
    expect(screen.getByRole("status")).toHaveTextContent("Scene 3 · 2 of 3");
    expect(screen.getByRole("status")).toHaveTextContent("Needs review");

    fireEvent.ended(audioElement());
    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-5");
    expect(play).toHaveBeenCalledTimes(3);

    fireEvent.ended(audioElement());
    expect(lastPlayingScene(onPlayingSceneChange)).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Finished playing all scenes.");
    expect(screen.getByRole("button", { name: "Play all" })).toBeInTheDocument();
  });

  it("shows the live status of the playing scene", () => {
    const { rerender } = renderPlayer();
    fireEvent.click(screen.getByRole("button", { name: "Play all" }));
    fireEvent.ended(audioElement());
    expect(screen.getByRole("status")).toHaveTextContent("Needs review");

    const approvedThree = SCENES.map((item) =>
      item.id === "scene-3" && item.current_audio
        ? { ...item, current_audio: { ...item.current_audio, status: "approved" as const } }
        : item,
    );
    rerender(<PlayAllPlayer scenes={approvedThree} onPlayingSceneChange={vi.fn()} />);

    expect(screen.getByRole("status")).toHaveTextContent("Scene 3 · 2 of 3");
    expect(screen.getByRole("status")).toHaveTextContent("Approved");
  });

  it("pauses, resumes, skips, and stops", () => {
    const { onPlayingSceneChange } = renderPlayer();
    fireEvent.click(screen.getByRole("button", { name: "Play all" }));

    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(pause).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(play).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next scene" }));
    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-3");

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(lastPlayingScene(onPlayingSceneChange)).toBeNull();
    expect(screen.getByRole("button", { name: "Play all" })).toBeInTheDocument();
    expect(screen.getByRole("status")).not.toHaveTextContent("Finished");
  });

  it("skips a track that fails to load", () => {
    const { onPlayingSceneChange } = renderPlayer();
    fireEvent.click(screen.getByRole("button", { name: "Play all" }));

    fireEvent.error(audioElement());

    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-3");
  });

  it("keeps the queue it started with when scenes change during playback", () => {
    const { rerender, onPlayingSceneChange } = renderPlayer();
    fireEvent.click(screen.getByRole("button", { name: "Play all" }));

    // Scene 4 finishes generating while scene 1 plays.
    const withFourReady = SCENES.map((item, index) =>
      index === 3 ? scene(4, "pending_approval") : item,
    );
    rerender(<PlayAllPlayer scenes={withFourReady} onPlayingSceneChange={onPlayingSceneChange} />);
    fireEvent.ended(audioElement());
    fireEvent.ended(audioElement());

    expect(lastPlayingScene(onPlayingSceneChange)).toBe("scene-5");
    expect(screen.getByRole("status")).toHaveTextContent("3 of 3");
  });

  it("cannot start without playable audio", () => {
    renderPlayer([scene(1, null), scene(2, "generating")]);

    expect(screen.getByRole("button", { name: "Play all" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("No audio to play yet.");
  });
});
