import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { makeCharacter, makeLine } from "@/test/fixtures";

import { DialogueLineEditor } from "./dialogue-line-editor";

const ada = makeCharacter({ id: "ada", name: "Ada" });

function renderEditor(onSave = vi.fn(async () => undefined)) {
  render(
    <DialogueLineEditor
      line={makeLine({ id: "l-1", scene_id: "s-1", character_id: "ada", text: "Hi." })}
      lineNumber={1}
      cast={[ada]}
      isDisabled={false}
      canMoveUp={false}
      canMoveDown={false}
      onSave={onSave}
      onMove={() => {}}
      onDelete={() => {}}
      onDirtyChange={() => {}}
    />,
  );
  return onSave;
}

describe("DialogueLineEditor", () => {
  it("saves edited text when the field loses focus", async () => {
    const onSave = renderEditor();
    const text = screen.getByLabelText("Line 1 text");
    fireEvent.change(text, { target: { value: "Hello!" } });
    expect(screen.getByText("Unsaved")).toBeInTheDocument();
    fireEvent.blur(text);

    await vi.waitFor(() => expect(onSave).toHaveBeenCalledWith({ text: "Hello!" }));
  });

  it("switches to the narrator with an explicit null speaker", async () => {
    const onSave = renderEditor();
    fireEvent.change(screen.getByLabelText("Line 1 speaker"), { target: { value: "" } });
    await vi.waitFor(() => expect(onSave).toHaveBeenCalledWith({ character_id: null }));
  });

  it("does not save empty text", () => {
    const onSave = renderEditor();
    const text = screen.getByLabelText("Line 1 text");
    fireEvent.change(text, { target: { value: "  " } });
    fireEvent.blur(text);

    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText("A line can't be empty.")).toBeInTheDocument();
  });
});
