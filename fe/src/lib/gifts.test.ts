import { describe, expect, it } from "vitest";

import type { CatalogRead } from "@/lib/api-client";
import { canBuyCredits, giftCodeFrom, isPostponed, laterValue, shortHash } from "@/lib/gifts";

const CATALOG: CatalogRead = {
  provider: "paddle",
  credit_cost_usd: "0.004",
  credits_per_video_minute: 500,
  plans: [],
  packs: [],
};

describe("gifts", () => {
  it("holds a gift back only for the session that pressed Later", () => {
    const stored = laterValue("g1", "token-a");
    expect(isPostponed(stored, "g1", "token-a")).toBe(true);
    expect(isPostponed(stored, "g1", "token-b")).toBe(false);
    expect(isPostponed(stored, "g2", "token-a")).toBe(false);
    expect(isPostponed(null, "g1", "token-a")).toBe(false);
    expect(stored).not.toContain("token-a");
  });

  it("hashes to eight hex digits", () => {
    expect(shortHash("")).toBe("811c9dc5");
    expect(shortHash("abc")).toMatch(/^[0-9a-f]{8}$/);
    expect(shortHash("abc")).not.toBe(shortHash("abd"));
  });

  it("reads a gift code from the query", () => {
    expect(giftCodeFrom(new URLSearchParams("gift=%20friends-25%20"))).toBe("FRIENDS-25");
    expect(giftCodeFrom(new URLSearchParams("gift="))).toBeNull();
    expect(giftCodeFrom(new URLSearchParams("tab=1"))).toBeNull();
    expect(giftCodeFrom(null)).toBeNull();
  });

  it("buys credits only through Paddle with a published catalog", () => {
    const draftPlan = {
      id: "p",
      code: "starter",
      name: {},
      description: {},
      is_draft: true,
      entitlements: {},
      prices: [],
    };
    expect(canBuyCredits(CATALOG)).toBe(true);
    expect(canBuyCredits({ ...CATALOG, provider: "fake" })).toBe(false);
    expect(canBuyCredits({ ...CATALOG, plans: [draftPlan] })).toBe(false);
    expect(canBuyCredits(undefined)).toBe(false);
  });
});
