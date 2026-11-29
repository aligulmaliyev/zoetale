import { describe, expect, it } from "vitest";

import { storagePercent } from "./storage-bar";

describe("storagePercent", () => {
  it("rounds to whole percent and never goes above 100", () => {
    expect(storagePercent({ used_bytes: 0, limit_bytes: 100 })).toBe(0);
    expect(storagePercent({ used_bytes: 333, limit_bytes: 1000 })).toBe(33);
    expect(storagePercent({ used_bytes: 1500, limit_bytes: 1000 })).toBe(100);
  });

  it("treats a zero quota as full once anything is stored", () => {
    expect(storagePercent({ used_bytes: 0, limit_bytes: 0 })).toBe(0);
    expect(storagePercent({ used_bytes: 1, limit_bytes: 0 })).toBe(100);
  });
});
