import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api-client";
import { makeScene } from "@/test/fixtures";

import { SceneScriptEditor, type SceneScriptEditorProps } from "./scene-script-editor";

function renderEditor(overrides: Partial<SceneScriptEditorProps> = {}) {
  const scene = overrides.scene ?? makeScene({ id: "scene-1" });
  const props: SceneScriptEditorProps = {
    scene,
    sceneNumber: 2,
    narration: scene.narration,
    imagePrompt: scene.image_prompt,
    isDirty: false,
    isSaving: false,
    isApproving: false,
    isDeleting: false,
    isReordering: false,
    isLocked: false,
    canMoveUp: true,
    canMoveDown: true,
    error: null,
    onChange: vi.fn(),
    onSave: vi.fn(),
    onDiscard: vi.fn(),
    onApprove: vi.fn(),
    onMoveUp: vi.fn(),
    onMoveDown: vi.fn(),
    onDelete: vi.fn(),
    ...overrides,
  };
  render(<SceneScriptEditor {...props} />);
  return props;
}

describe("SceneScriptEditor: split and merge", () => {
  it("splits the saved narration where the cursor is", () => {
    const onSplit = vi.fn();
    renderEditor({ narration: "First part. Second part.", onSplit });
    const textarea = screen.getByLabelText<HTMLTextAreaElement>("Narration");
    const split = screen.getByRole("button", { name: /Place the cursor/ });
    expect(split).toBeDisabled();

    textarea.setSelectionRange(12, 12);
    fireEvent.select(textarea);
    fireEvent.click(screen.getByRole("button", { name: "Split scene 2 at the cursor" }));

    expect(onSplit).toHaveBeenCalledWith(12);
  });

  it("asks before merging with the next scene", () => {
    const onMergeNext = vi.fn();
    renderEditor({ onMergeNext });

    fireEvent.click(screen.getByRole("button", { name: "Merge scene 2 with the next one" }));
    const dialog = screen.getByRole("alertdialog", { name: "Merge with the next scene?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Merge" }));

    expect(onMergeNext).toHaveBeenCalledTimes(1);
  });
});

describe("SceneScriptEditor", () => {
  it("shows the scene text, number, and status", () => {
    renderEditor({ narration: "Lava flows.", imagePrompt: "A glowing river of lava." });
    expect(screen.getByRole("heading", { name: "Scene 2" })).toBeInTheDocument();
    expect(screen.getByLabelText("Narration")).toHaveValue("Lava flows.");
    expect(screen.getByLabelText("Image prompt")).toHaveValue("A glowing river of lava.");
    expect(screen.getByText("Needs review")).toBeInTheDocument();
  });

  it("reports each keystroke as a change but does not save it", () => {
    const props = renderEditor();
    fireEvent.change(screen.getByLabelText("Narration"), { target: { value: "New text" } });
    expect(props.onChange).toHaveBeenCalledWith("narration", "New text");
    expect(props.onSave).not.toHaveBeenCalled();
  });

  it("saves on blur only when there are unsaved edits", () => {
    const clean = renderEditor();
    fireEvent.blur(screen.getByLabelText("Narration"));
    expect(clean.onSave).not.toHaveBeenCalled();
  });

  it("saves a dirty field on blur", () => {
    const props = renderEditor({ isDirty: true });
    fireEvent.blur(screen.getByLabelText("Image prompt"));
    expect(props.onSave).toHaveBeenCalledTimes(1);
  });

  it("does not save on blur when focus moves to Discard", () => {
    const props = renderEditor({ isDirty: true });
    const discard = screen.getByRole("button", { name: "Discard" });
    fireEvent.blur(screen.getByLabelText("Narration"), { relatedTarget: discard });
    expect(props.onSave).not.toHaveBeenCalled();
    fireEvent.click(discard);
    expect(props.onDiscard).toHaveBeenCalledTimes(1);
  });

  it("offers an explicit Save button while dirty", () => {
    const props = renderEditor({ isDirty: true });
    expect(screen.getByText("Unsaved changes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(props.onSave).toHaveBeenCalledTimes(1);
  });

  it("allows approving a scene that needs review", () => {
    const props = renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(props.onApprove).toHaveBeenCalledTimes(1);
  });

  it("disables Approve for an approved scene without edits", () => {
    renderEditor({ scene: makeScene({ id: "scene-1", script_status: "approved" }) });
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
  });

  it("allows approving an approved scene again after it was edited", () => {
    renderEditor({
      scene: makeScene({ id: "scene-1", script_status: "approved" }),
      isDirty: true,
    });
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("says it is saving while an approval waits for the save", () => {
    renderEditor({ isDirty: true, isSaving: true, isApproving: true });
    const approve = screen.getByRole("button", { name: "Saving…" });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAttribute("aria-busy", "true");
  });

  it("disables move buttons at the edges of the list", () => {
    renderEditor({ canMoveUp: false, canMoveDown: true });
    expect(screen.getByRole("button", { name: "Move scene 2 up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move scene 2 down" })).toBeEnabled();
  });

  it("disables move buttons while a reorder request is in flight", () => {
    renderEditor({ isReordering: true });
    expect(screen.getByRole("button", { name: "Move scene 2 up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move scene 2 down" })).toBeDisabled();
  });

  it("asks for confirmation before deleting", () => {
    const props = renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Delete scene 2" }));
    expect(props.onDelete).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "Delete this scene?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(props.onDelete).toHaveBeenCalledTimes(1);
  });

  it("locks every control while the script is being generated", () => {
    renderEditor({ isLocked: true });
    expect(screen.getByLabelText("Narration")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete scene 2" })).toBeDisabled();
  });

  it("shows a 409 from the API as readable text, not JSON", () => {
    renderEditor({
      error: new ApiError(409, "invalid_transition", "Wait for the image to finish generating."),
    });
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("This action isn't possible right now");
    expect(alert).toHaveTextContent("Wait for the image to finish generating.");
    expect(alert.textContent).not.toContain("{");
  });
});
