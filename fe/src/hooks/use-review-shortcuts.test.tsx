import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useReviewShortcuts } from "./use-review-shortcuts";

function Page({ onApprove, onHelp }: { onApprove: () => void; onHelp: () => void }) {
  useReviewShortcuts({ onHelp });
  return (
    <>
      <article data-scene-card="" tabIndex={-1} aria-label="Scene 1">
        <button type="button" data-shortcut="approve" onClick={onApprove}>
          Approve 1
        </button>
      </article>
      <article data-scene-card="" tabIndex={-1} aria-label="Scene 2">
        <button type="button" data-shortcut="approve" disabled>
          Approve 2
        </button>
        <textarea aria-label="Prompt" />
      </article>
    </>
  );
}

describe("useReviewShortcuts", () => {
  it("moves between scenes with J and K and approves the focused one with A", () => {
    const onApprove = vi.fn();
    render(<Page onApprove={onApprove} onHelp={vi.fn()} />);
    Element.prototype.scrollIntoView = vi.fn();

    fireEvent.keyDown(document.body, { key: "j" });
    expect(screen.getByRole("article", { name: "Scene 1" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "a" });
    expect(onApprove).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.activeElement ?? document.body, { key: "j" });
    expect(screen.getByRole("article", { name: "Scene 2" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "a" });
    expect(onApprove).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.activeElement ?? document.body, { key: "k" });
    expect(screen.getByRole("article", { name: "Scene 1" })).toHaveFocus();
  });

  it("leaves typing alone and opens the list with ?", () => {
    const onHelp = vi.fn();
    render(<Page onApprove={vi.fn()} onHelp={onHelp} />);
    const prompt = screen.getByRole("textbox", { name: "Prompt" });
    prompt.focus();

    fireEvent.keyDown(prompt, { key: "j" });
    expect(prompt).toHaveFocus();
    fireEvent.keyDown(document.body, { key: "?" });
    expect(onHelp).toHaveBeenCalledTimes(1);
  });
});
