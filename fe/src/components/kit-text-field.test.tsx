import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { KitTextField } from "./kit-text-field";

describe("KitTextField", () => {
  it("reports the choice with its label and hint", () => {
    const onChange = vi.fn();
    render(<KitTextField checked={false} isDisabled={false} onChange={onChange} />);

    const checkbox = screen.getByRole("checkbox", { name: "Allow numbers and names on clothing" });
    expect(checkbox).toHaveAccessibleDescription(expect.stringContaining("shirt numbers"));
    fireEvent.click(checkbox);

    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("is locked while it is saved", () => {
    render(<KitTextField checked isDisabled={false} isSaving onChange={vi.fn()} />);

    expect(screen.getByRole("checkbox")).toBeChecked();
    expect(screen.getByRole("checkbox")).toBeDisabled();
  });
});
