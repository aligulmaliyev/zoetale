import { describe, expect, it } from "vitest";

import { comparisonPair, togglePick } from "@/components/version-compare";

const v1 = { id: "v1", is_current: false };
const v2 = { id: "v2", is_current: false };
const v3 = { id: "v3", is_current: true };
const versions = [v3, v2, v1];

describe("comparisonPair", () => {
  it("puts one picked version beside the current one", () => {
    expect(comparisonPair(versions, ["v1"])).toEqual([v3, v1]);
  });

  it("compares two picked versions in the order they were picked", () => {
    expect(comparisonPair(versions, ["v1", "v2"])).toEqual([v1, v2]);
  });

  it("has nothing to compare for the current version alone or a vanished one", () => {
    expect(comparisonPair(versions, ["v3"])).toBeNull();
    expect(comparisonPair(versions, ["gone"])).toBeNull();
    expect(comparisonPair(versions, [])).toBeNull();
  });
});

describe("togglePick", () => {
  it("adds, removes, and keeps the two latest picks", () => {
    expect(togglePick([], "v1")).toEqual(["v1"]);
    expect(togglePick(["v1"], "v1")).toEqual([]);
    expect(togglePick(["v1", "v2"], "v3")).toEqual(["v2", "v3"]);
  });
});
