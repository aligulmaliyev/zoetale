import { describe, expect, it } from "vitest";

import {
  MAX_PRONUNCIATIONS,
  isSamePronunciations,
  pronunciationProblem,
} from "@/lib/pronunciations";

describe("pronunciationProblem", () => {
  it("accepts a valid list", () => {
    expect(pronunciationProblem([{ word: "Kama", say: "Qama" }])).toBeNull();
    expect(pronunciationProblem([])).toBeNull();
  });

  it("finds an empty word or pronunciation", () => {
    expect(pronunciationProblem([{ word: " ", say: "Qama" }])).toEqual({ kind: "empty", index: 0 });
  });

  it("finds a text over its limit", () => {
    expect(pronunciationProblem([{ word: "a".repeat(61), say: "b" }])).toEqual({
      kind: "tooLong",
      index: 0,
    });
    expect(pronunciationProblem([{ word: "a", say: "b".repeat(121) }])?.kind).toBe("tooLong");
  });

  it("finds a word listed twice, ignoring case", () => {
    expect(
      pronunciationProblem([
        { word: "Kama", say: "Qama" },
        { word: "kama ", say: "Kaama" },
      ]),
    ).toEqual({ kind: "duplicate", index: 1, word: "kama" });
  });

  it("limits the list", () => {
    const entries = Array.from({ length: MAX_PRONUNCIATIONS + 1 }, (_, index) => ({
      word: `w${index}`,
      say: "s",
    }));
    expect(pronunciationProblem(entries)).toEqual({ kind: "tooMany" });
  });
});

describe("isSamePronunciations", () => {
  it("compares trimmed entries in order", () => {
    expect(isSamePronunciations([{ word: "A ", say: "b" }], [{ word: "A", say: "b" }])).toBe(true);
    expect(isSamePronunciations([{ word: "A", say: "b" }], [])).toBe(false);
  });
});
