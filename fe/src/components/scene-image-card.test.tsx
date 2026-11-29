import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { SceneRead } from "@/lib/api-client";
import { makeImage, makeScene } from "@/test/fixtures";

import { SceneImageCard, type SceneImageCardProps } from "./scene-image-card";

const SCENE_ID = "scene-1";

function sceneWith(overrides: Partial<SceneRead> = {}): SceneRead {
  return makeScene({
    id: SCENE_ID,
    narration: "Lava flows down the mountain.",
    image_prompt: "A glowing lava river",
    script_status: "approved",
    current_image: makeImage({ id: "image-1", scene_id: SCENE_ID, version: 2 }),
    ...overrides,
  });
}

function renderCard(overrides: Partial<SceneImageCardProps> = {}) {
  const scene = overrides.scene ?? sceneWith();
  const props: SceneImageCardProps = {
    scene,
    sceneNumber: 1,
    aspectRatio: "16:9",
    isReference: false,
    imagePrompt: scene.image_prompt,
    isDirty: false,
    isSaving: false,
    isApproving: false,
    isRegenerating: false,
    isLocked: false,
    error: null,
    onPromptChange: vi.fn(),
    onSavePrompt: vi.fn(),
    onDiscardPrompt: vi.fn(),
    onApprove: vi.fn(),
    onRegenerate: vi.fn(),
    onEnlarge: vi.fn(),
    ...overrides,
  };
  // The card reads its regenerate price from the project's estimates (M36).
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <SceneImageCard {...props} />
    </QueryClientProvider>,
  );
  return props;
}

describe("SceneImageCard", () => {
  it("shows the current image lazily, with its scene, status and narration", () => {
    renderCard({ isReference: true });

    const image = screen.getByRole("img", { name: "Scene 1 image, version 2" });
    expect(image).toHaveAttribute("loading", "lazy");
    expect(image).toHaveAttribute("sizes", expect.stringContaining("432px"));
    expect(image).toHaveAttribute("src", "http://api.test/api/v1/assets/images/image-1/file?v=2");
    expect(screen.getByRole("heading", { name: "Scene 1" })).toBeInTheDocument();
    expect(screen.getByText("Reference")).toBeInTheDocument();
    expect(screen.getByText("Needs review")).toBeInTheDocument();
    expect(screen.getByText("Lava flows down the mountain.")).toBeInTheDocument();
  });

  it("uses a portrait frame and sizes for 9:16 projects", () => {
    renderCard({ aspectRatio: "9:16" });

    const image = screen.getByRole("img");
    expect(image.closest(".aspect-\\[9\\/16\\]")).not.toBeNull();
    expect(image).toHaveAttribute("sizes", expect.stringContaining("280px"));
  });

  it("approves, regenerates and enlarges a pending image", () => {
    const props = renderCard();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(screen.getByRole("button", { name: "Regenerate" }));
    fireEvent.click(screen.getByRole("button", { name: "Enlarge scene 1 image" }));

    expect(props.onApprove).toHaveBeenCalledOnce();
    expect(props.onRegenerate).toHaveBeenCalledOnce();
    expect(props.onEnlarge).toHaveBeenCalledOnce();
  });

  it("explains an image Gemini blocked", () => {
    renderCard({
      scene: sceneWith({
        current_image: makeImage({
          id: "image-1",
          scene_id: SCENE_ID,
          status: "failed",
          error_message: "Gemini HTTP 400: Image generation blocked for unspecified reasons.",
        }),
      }),
    });

    expect(
      screen.getByText(
        "Blocked by Gemini. Real names, club crests or brand names in the prompt often cause this.",
      ),
    ).toBeInTheDocument();
  });

  it("asks before the crowd toggle sends a finished image back to draft", () => {
    renderCard();

    const toggle = screen.getByRole("checkbox", { name: "Crowd in background" });
    expect(toggle).not.toBeChecked();
    fireEvent.click(toggle);

    expect(
      screen.getByRole("alertdialog", { name: "Change the crowd in scene 1?" }),
    ).toBeInTheDocument();
  });

  it("locks the crowd toggle while the image is generating", () => {
    renderCard({
      scene: sceneWith({
        has_background_crowd: true,
        current_image: makeImage({ id: "image-1", scene_id: SCENE_ID, status: "generating" }),
      }),
    });

    const toggle = screen.getByRole("checkbox", { name: "Crowd in background" });
    expect(toggle).toBeChecked();
    expect(toggle).toBeDisabled();
  });

  it("offers no Approve once the image is approved", () => {
    renderCard({
      scene: sceneWith({
        current_image: makeImage({ id: "image-1", scene_id: SCENE_ID, status: "approved" }),
      }),
    });

    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeEnabled();
  });

  it("shows a failed image's error and retries it", () => {
    const props = renderCard({
      scene: sceneWith({
        current_image: makeImage({
          id: "image-1",
          scene_id: SCENE_ID,
          status: "failed",
          file_url: null,
          error_message: "Model not available on this API tier; enable billing.",
        }),
      }),
    });

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Model not available on this API tier; enable billing.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(props.onRegenerate).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("shows progress and no actions while generating", () => {
    renderCard({
      scene: sceneWith({
        current_image: makeImage({
          id: "image-1",
          scene_id: SCENE_ID,
          status: "generating",
          file_url: null,
        }),
      }),
    });

    expect(screen.getByText("Generating image…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("opens the prompt editor and reports edits", () => {
    const props = renderCard();

    fireEvent.click(screen.getByRole("button", { name: "Edit prompt" }));
    const prompt = screen.getByLabelText("Image prompt");
    fireEvent.change(prompt, { target: { value: "A calm lava lake" } });

    expect(props.onPromptChange).toHaveBeenCalledWith("A calm lava lake");
  });

  it("keeps a dirty prompt open, saves it on blur and blocks regenerating until saved", () => {
    const props = renderCard({ imagePrompt: "A calm lava lake", isDirty: true });

    const prompt = screen.getByLabelText("Image prompt");
    expect(prompt).toHaveValue("A calm lava lake");
    fireEvent.blur(prompt);

    expect(props.onSavePrompt).toHaveBeenCalledOnce();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeDisabled();
  });

  it("keeps an approved script approved: no prompt approval, regenerate stays available", () => {
    renderCard({
      scene: sceneWith({
        current_image: makeImage({ id: "image-1", scene_id: SCENE_ID, status: "draft" }),
      }),
    });

    expect(screen.queryByRole("button", { name: /approve prompt/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeEnabled();
  });

  it("locks image actions while the project is back at the Script stage", () => {
    renderCard({ isLocked: true });

    expect(screen.getByRole("button", { name: "Regenerate" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
  });

  it("marks an invalidated image as stale", () => {
    renderCard({
      scene: sceneWith({
        current_image: makeImage({ id: "image-1", scene_id: SCENE_ID, status: "draft" }),
      }),
    });

    expect(screen.getByText(/no longer matches its prompt/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("shows an empty frame without an image", () => {
    renderCard({ scene: sceneWith({ current_image: null }) });

    expect(screen.getByText("No image yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
  });
});

describe("SceneImageCard: change with words", () => {
  it("sends the instruction and closes the form once the edit is queued", async () => {
    const onEdit = vi.fn().mockResolvedValue(undefined);
    renderCard({ onEdit });

    fireEvent.click(screen.getByRole("button", { name: "Change with words" }));
    fireEvent.change(screen.getByLabelText("What should change?"), {
      target: { value: "  make the sky stormy " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply the change" }));

    expect(onEdit).toHaveBeenCalledWith("make the sky stormy");
    expect(await screen.findByRole("button", { name: "Change with words" })).toBeInTheDocument();
  });

  it("is not offered while the image is generating", () => {
    renderCard({
      onEdit: vi.fn(),
      scene: sceneWith({
        current_image: makeImage({
          id: "image-1",
          scene_id: SCENE_ID,
          status: "generating",
          file_url: null,
        }),
      }),
    });
    expect(screen.queryByRole("button", { name: "Change with words" })).not.toBeInTheDocument();
  });
});
