import { describe, expect, it } from "vitest";

import { formatCredits, toCredits } from "@/lib/credits";

describe("credits", () => {
  it("rounds up like the server and never adds a credit for float noise", () => {
    expect(toCredits(0.152)).toBe(38);
    expect(toCredits(0.0041)).toBe(2);
    expect(toCredits(1.2)).toBe(300);
    expect(toCredits(0)).toBe(0);
    expect(toCredits(1, 0.01)).toBe(100);
  });

  it("groups thousands in each language", () => {
    expect(formatCredits(1240, "en")).toBe("1,240");
    expect(formatCredits(1240, "az")).toBe("1.240");
    expect(formatCredits(-5, "en")).toBe("-5");
  });
});
