import { describe, expect, it } from "vitest";

import { DEFAULT_DENSITY, densityCookie, toDensity } from "./density";

describe("toDensity", () => {
  it("keeps a supported density", () => {
    expect(toDensity("compact")).toBe("compact");
    expect(toDensity("comfortable")).toBe("comfortable");
  });

  it("falls back to compact for anything else", () => {
    expect(DEFAULT_DENSITY).toBe("compact");
    for (const value of [undefined, null, "", "Compact", "cozy", "comfortable "]) {
      expect(toDensity(value)).toBe("compact");
    }
  });

  it("round-trips through the cookie it writes", () => {
    for (const density of ["compact", "comfortable"] as const) {
      const cookie = densityCookie(density);
      expect(cookie).toMatch(/^density=[a-z]+; path=\/; max-age=31536000; samesite=lax$/);
      expect(toDensity(cookie.split(";")[0].split("=")[1])).toBe(density);
    }
  });
});
