import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { makeCharacter } from "@/test/fixtures";

import { ReadyBadge } from "./ready-badge";

describe("ReadyBadge", () => {
  it("says Ready for a ready character", () => {
    render(<ReadyBadge character={makeCharacter({ id: "a", name: "Ada" })} />);
    expect(screen.getByText("Ready")).toBeInTheDocument();
  });

  it("says Not ready with the reasons for screen readers", () => {
    render(
      <ReadyBadge character={makeCharacter({ id: "a", name: "Ada" }, { main: "approved" })} />,
    );
    expect(screen.getByText("Not ready")).toBeInTheDocument();
    expect(screen.getByText(/Turnaround: 0 of 3 approved/)).toHaveClass("sr-only");
  });
});
