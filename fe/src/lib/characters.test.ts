import { describe, expect, it } from "vitest";

import { en } from "@/i18n/messages/en";
import { makeCharacter } from "@/test/fixtures";

import {
  canJoinCast,
  initials,
  narrationCastIssue,
  readinessIssues,
  referenceViewCounts,
  sentViewCounts,
  turnaroundViewsToGenerate,
} from "./characters";

describe("readinessIssues", () => {
  it("is empty for a ready character", () => {
    expect(readinessIssues(makeCharacter({ id: "c", name: "Mira" }), en)).toEqual([]);
  });

  it("names every missing step", () => {
    const character = makeCharacter(
      { id: "c", name: "Mira", is_voice_valid: false },
      { main: "pending_approval", three_quarter: "approved", side: "draft" },
    );
    expect(readinessIssues(character, en)).toEqual([
      "Main design not approved",
      "Turnaround: 1 of 3 approved",
      "No valid voice",
    ]);
  });
});

describe("canJoinCast", () => {
  it("needs a ready character that is not archived", () => {
    expect(canJoinCast(makeCharacter({ id: "a", name: "A" }))).toBe(true);
    expect(canJoinCast(makeCharacter({ id: "b", name: "B", is_archived: true }))).toBe(false);
    expect(canJoinCast(makeCharacter({ id: "c", name: "C" }, { main: "approved" }))).toBe(false);
  });
});

describe("turnaroundViewsToGenerate", () => {
  it("lists missing, draft, and failed turnaround views", () => {
    const character = makeCharacter(
      { id: "c", name: "Mira" },
      { main: "approved", three_quarter: "approved", side: "failed" },
    );
    expect(turnaroundViewsToGenerate(character)).toEqual(["side", "back"]);
  });
});

describe("referenceViewCounts", () => {
  it.each([
    [1, [4]],
    [2, [2, 2]],
    [3, [2, 1, 1]],
    [4, [1, 1, 1, 1]],
    [6, [1, 1, 1, 1, 0, 0]],
    [0, []],
  ])("shares a budget of 4 between %i characters", (count, expected) => {
    expect(referenceViewCounts(count)).toEqual(expected);
  });
});

describe("sentViewCounts", () => {
  it("never counts more views than a character has approved", () => {
    const full = makeCharacter({ id: "a", name: "A" });
    const mainOnly = makeCharacter({ id: "b", name: "B" }, { main: "approved" });
    expect(sentViewCounts([mainOnly])).toEqual([1]);
    expect(sentViewCounts([full, mainOnly])).toEqual([2, 1]);
    expect(sentViewCounts([full])).toEqual([4]);
  });
});

describe("narrationCastIssue", () => {
  it("needs an approved main design and a character that is not archived", () => {
    expect(narrationCastIssue(makeCharacter({ id: "a", name: "A" }, { main: "approved" }))).toBe(
      null,
    );
    expect(
      narrationCastIssue(makeCharacter({ id: "b", name: "B" }, { main: "pending_approval" })),
    ).toBe("noMain");
    expect(narrationCastIssue(makeCharacter({ id: "c", name: "C", is_archived: true }))).toBe(
      "archived",
    );
  });
});

describe("initials", () => {
  it("takes the first letters of two words, or two letters of one", () => {
    expect(initials("Mira Stone")).toBe("MS");
    expect(initials("max")).toBe("MA");
  });
});
