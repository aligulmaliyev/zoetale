import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AudioAssetRead, SceneRead } from "@/lib/api-client";
import { makeAudio, makeImage, makeScene } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { SceneAudioRow, type SceneAudioRowProps } from "./scene-audio-row";

const SUBTITLE_PATH = "/assets/audio/audio-1/file?kind=subtitle&v=1";
const SRT =
  "1\n00:00:00,000 --> 00:00:01,000\nLava flows\n\n2\n00:00:01,000 --> 00:00:02,000\ndown.\n";

function sceneWith(
  audio: Partial<AudioAssetRead> | null,
  overrides: Partial<SceneRead> = {},
): SceneRead {
  return makeScene({
    id: "scene-1",
    narration: "Lava flows down.",
    script_status: "approved",
    current_image: makeImage({ id: "image-1", scene_id: "scene-1", status: "approved" }),
    current_audio:
      audio === null ? null : makeAudio({ id: "audio-1", scene_id: "scene-1", ...audio }),
    ...overrides,
  });
}

function renderRow(scene: SceneRead, props: Partial<SceneAudioRowProps> = {}) {
  const handlers = {
    onNarrationChange: vi.fn(),
    onSaveNarration: vi.fn(),
    onDiscardNarration: vi.fn(),
    onConfirmText: vi.fn(),
    onApprove: vi.fn(),
    onRegenerate: vi.fn(),
  };
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <SceneAudioRow
        scene={scene}
        sceneNumber={1}
        aspectRatio="16:9"
        narration={scene.narration}
        isDirty={false}
        isSaving={false}
        isApproving={false}
        isRegenerating={false}
        isConfirmingText={false}
        isLocked={false}
        isPlaying={false}
        error={null}
        {...handlers}
        {...props}
      />
    </QueryClientProvider>,
  );
  return handlers;
}

function mockSubtitles(text = SRT) {
  return mockApi({ [`GET ${SUBTITLE_PATH}`]: () => new Response(text) });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("SceneAudioRow", () => {
  it("shows the thumbnail, narration, player with duration, status, and actions", async () => {
    mockSubtitles();
    const handlers = renderRow(sceneWith({ status: "pending_approval", duration_ms: 7400 }));

    expect(screen.getByRole("heading", { name: "Scene 1" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Scene 1 image" })).toBeInTheDocument();
    expect(screen.getByText("Lava flows down.")).toBeInTheDocument();
    expect(screen.getByLabelText("Scene 1 narration")).toHaveAttribute(
      "src",
      "http://api.test/api/v1/assets/audio/audio-1/file?v=1",
    );
    expect(screen.getByText("Duration 0:07")).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    expect(handlers.onApprove).toHaveBeenCalledOnce();
    expect(handlers.onRegenerate).toHaveBeenCalledOnce();
  });

  it("offers no approve once approved, but still regenerate", () => {
    mockSubtitles();
    renderRow(sceneWith({ status: "approved" }));

    expect(screen.getByText("Approved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeEnabled();
  });

  it("shows a failed audio's error and retries it", () => {
    mockApi({});
    const handlers = renderRow(
      sceneWith({
        status: "failed",
        file_url: null,
        subtitle_url: null,
        error_message: "TTS timed out",
      }),
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Audio generation failed");
    expect(alert).toHaveTextContent("TTS timed out");
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(handlers.onRegenerate).toHaveBeenCalledOnce();
  });

  it("shows progress while generating, with no actions", () => {
    mockApi({});
    renderRow(sceneWith({ status: "generating", file_url: null, subtitle_url: null }));

    expect(screen.getByText("Generating audio…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("offers to generate audio for a scene without any", () => {
    mockApi({});
    const handlers = renderRow(sceneWith(null));

    expect(screen.getByText("No audio yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Generate audio" }));
    expect(handlers.onRegenerate).toHaveBeenCalledOnce();
  });

  it("shows the narration once, with no copy of it as subtitles (M36)", () => {
    mockSubtitles();
    renderRow(sceneWith({ status: "approved" }));

    expect(screen.getAllByText("Lava flows down.")).toHaveLength(1);
    expect(screen.queryByText("Subtitles")).not.toBeInTheDocument();
  });

  it("marks stale audio and keeps its player", () => {
    mockApi({});
    renderRow(sceneWith({ status: "draft" }));

    expect(
      screen.getByText("This audio no longer matches its narration. Regenerate it."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Scene 1 narration")).toBeInTheDocument();
  });

  it("asks to confirm a changed narration, and blocks audio actions until then", () => {
    mockSubtitles();
    const handlers = renderRow(
      sceneWith({ status: "draft" }, { script_status: "pending_approval" }),
    );

    expect(
      screen.getByText("The narration changed. Confirm the text to continue with its audio."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Confirm text" }));
    expect(handlers.onConfirmText).toHaveBeenCalledOnce();
  });

  it("edits the narration inline and saves it", () => {
    mockSubtitles();
    const handlers = renderRow(sceneWith({ status: "approved" }), {
      isDirty: true,
      narration: "Lava flows fast.",
    });

    const textarea = screen.getByRole("textbox", { name: "Narration" });
    expect(textarea).toHaveValue("Lava flows fast.");
    fireEvent.change(textarea, { target: { value: "Lava flows faster." } });
    expect(handlers.onNarrationChange).toHaveBeenCalledWith("Lava flows faster.");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(handlers.onSaveNarration).toHaveBeenCalled();
    // A dirty narration needs confirming too; Confirm saves it first.
    expect(screen.getByRole("button", { name: "Confirm text" })).toBeInTheDocument();
  });

  it("highlights the row that Play all is playing", () => {
    mockSubtitles();
    renderRow(sceneWith({ status: "approved" }), { isPlaying: true });

    expect(screen.getByRole("article")).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("Now playing")).toBeInTheDocument();
    expect(screen.getByText("Approved")).toBeInTheDocument();
  });
});
