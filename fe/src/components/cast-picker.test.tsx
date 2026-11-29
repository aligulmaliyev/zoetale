import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import type { CharacterRead } from "@/lib/api-client";
import { makeCharacter } from "@/test/fixtures";

import { CastPicker } from "./cast-picker";

const ada = makeCharacter({ id: "ada", name: "Ada" });
const max = makeCharacter({ id: "max", name: "Max" });
const luna = makeCharacter(
  { id: "luna", name: "Luna" },
  { main: "approved", three_quarter: "approved" },
);
const zed = makeCharacter({ id: "zed", name: "Zed", is_voice_valid: false });
const old = makeCharacter({ id: "old", name: "Old Tom", is_archived: true });

function Harness({ characters, max: limit }: { characters: CharacterRead[]; max?: number }) {
  const [selected, setSelected] = useState<string[]>([]);
  return (
    <>
      <CastPicker
        characters={characters}
        selectedIds={selected}
        onChange={setSelected}
        max={limit}
      />
      <output data-testid="selected">{selected.join(",")}</output>
    </>
  );
}

describe("CastPicker", () => {
  it("picks ready characters in the order they are chosen", () => {
    render(<Harness characters={[ada, max]} />);
    fireEvent.click(screen.getByRole("checkbox", { name: /Max/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Ada/ }));

    expect(screen.getByTestId("selected")).toHaveTextContent("max,ada");
    expect(screen.getByText("2 of 6 selected")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Max/ }).closest("label")).toHaveTextContent("#1");
  });

  it("shows characters that are not ready, disabled, with the reason", () => {
    render(<Harness characters={[ada, luna, zed]} />);

    const lunaBox = screen.getByRole("checkbox", { name: /Luna/ });
    expect(lunaBox).toBeDisabled();
    expect(lunaBox).toHaveAccessibleDescription(/Turnaround: 1 of 3 approved/);
    const zedBox = screen.getByRole("checkbox", { name: /Zed/ });
    expect(zedBox).toBeDisabled();
    expect(zedBox).toHaveAccessibleDescription("No valid voice");
    expect(screen.getByRole("checkbox", { name: /Ada/ })).toBeEnabled();
  });

  it("lists archived characters in a collapsed section", () => {
    render(<Harness characters={[ada, old]} />);

    const summary = screen.getByText("Archived characters (1)");
    const details = summary.closest("details");
    if (!details) {
      throw new Error("Archived section not found");
    }
    expect(details).not.toHaveAttribute("open");
    const oldBox = within(details).getByRole("checkbox", { hidden: true, name: /Old Tom/ });
    expect(oldBox).toBeDisabled();
    expect(oldBox).toHaveAccessibleDescription("Archived");
  });

  it("disables the rest once the cast is full", () => {
    render(<Harness characters={[ada, max]} max={1} />);
    fireEvent.click(screen.getByRole("checkbox", { name: /Ada/ }));

    expect(screen.getByRole("checkbox", { name: /Max/ })).toBeDisabled();
    expect(screen.getByText(/The cast is full \(1\)/)).toBeInTheDocument();
  });
});
