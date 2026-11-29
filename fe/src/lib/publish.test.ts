import { describe, expect, it } from "vitest";

import { chapterLines, descriptionWithChapters, parseTags } from "./publish";

const KIT = {
  description: "  Why the sea is salty.  ",
  chapters: [
    { start_ms: 0, title: "Rivers" },
    { start_ms: 12000, title: "Rocks" },
    { start_ms: 75000, title: "The sea" },
  ],
};

describe("publish kit text", () => {
  it("writes YouTube chapter lines", () => {
    expect(chapterLines(KIT)).toBe("0:00 Rivers\n0:12 Rocks\n1:15 The sea");
  });

  it("puts the chapters after the description", () => {
    expect(descriptionWithChapters(KIT)).toBe(
      "Why the sea is salty.\n\n0:00 Rivers\n0:12 Rocks\n1:15 The sea",
    );
    expect(descriptionWithChapters({ ...KIT, chapters: [] })).toBe("Why the sea is salty.");
  });

  it("reads comma-separated tags", () => {
    expect(parseTags(" sea, salt ,, rivers ")).toEqual(["sea", "salt", "rivers"]);
  });
});
