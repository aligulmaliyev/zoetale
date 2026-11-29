import { describe, expect, it } from "vitest";

import { formatUsd, sumUsd } from "@/lib/money";

describe("formatUsd", () => {
  it("shows dollars with two decimals", () => {
    expect(formatUsd("1.2")).toBe("$1.20");
    expect(formatUsd("0")).toBe("$0.00");
    expect(formatUsd(1234.5)).toBe("$1,234.50");
    expect(formatUsd("12.3456")).toBe("$12.35");
  });

  it("keeps a fraction of a cent visible", () => {
    expect(formatUsd("0.0004")).toBe("$0.0004");
    expect(formatUsd("0.00370")).toBe("$0.0037");
  });

  it("shows a dash for a missing amount", () => {
    expect(formatUsd(null)).toBe("—");
    expect(formatUsd("")).toBe("—");
    expect(formatUsd("abc")).toBe("—");
  });

  it("adds up decimal strings, skipping unknown prices", () => {
    expect(sumUsd(["0.10", null, "0.25"])).toBeCloseTo(0.35);
  });
});
