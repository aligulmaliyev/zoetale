import { describe, expect, it } from "vitest";

import { restyleInstruction, restyleNames } from "@/lib/restyle";

describe("restyleNames", () => {
  it("names the shown cast members drawn in the project's style, in scene order", () => {
    const project = {
      library_cast: [
        { id: "a", name: "Ali", look: "project_style" },
        { id: "b", name: "Leyla", look: "library" },
        { id: "c", name: "Murad", look: "project_style" },
      ],
    } as Parameters<typeof restyleNames>[0];
    expect(restyleNames(project, { character_ids: ["c", "b", "a"] })).toEqual(["Murad", "Ali"]);
    expect(restyleNames(project, { character_ids: ["b"] })).toEqual([]);
  });
});

describe("restyleInstruction", () => {
  it("joins the names and quotes the style", () => {
    expect(restyleInstruction(["Ali", "Murad"], "  watercolour, soft light ")).toBe(
      "Redraw Ali and Murad in this style: watercolour, soft light; keep everything else.",
    );
  });

  it("cuts the style so the instruction stays within 500 characters", () => {
    const instruction = restyleInstruction(["Ali"], "x".repeat(800));
    expect(instruction).toHaveLength(500);
    expect(instruction.startsWith("Redraw Ali in this style: xxx")).toBe(true);
    expect(instruction.endsWith("x; keep everything else.")).toBe(true);
  });
});
