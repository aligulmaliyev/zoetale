import { describe, expect, it } from "vitest";

import type { CatalogRead, PlanRead } from "@/lib/api-client";
import {
  comparedRows,
  gigabytes,
  isClosedBeta,
  isDraftCatalog,
  planCredits,
  planMinutes,
  publicOffers,
} from "@/lib/pricing";

function plan(code: string, overrides: Partial<PlanRead> = {}): PlanRead {
  return {
    id: code,
    code,
    name: { en: code, az: code },
    description: {},
    is_draft: false,
    prices: [
      {
        id: `${code}-m`,
        interval: "month",
        amount_usd: "12.00",
        currency: "USD",
        is_available: true,
      },
    ],
    entitlements: { monthly_credits: 1200, end_card: false },
    ...overrides,
  };
}

function catalog(plans: PlanRead[], provider: CatalogRead["provider"] = "paddle"): CatalogRead {
  return { provider, plans, packs: [], credit_cost_usd: "0.004", credits_per_video_minute: 500 };
}

const free = plan("free", { prices: [], entitlements: { one_time_credits: 250, end_card: true } });

describe("public pricing", () => {
  it("counts monthly credits, or the free plan's credits once", () => {
    expect(planCredits(plan("starter"))).toEqual({ credits: 1200, isMonthly: true });
    expect(planCredits(free)).toEqual({ credits: 250, isMonthly: false });
    expect(planCredits(plan("x", { entitlements: {} }))).toBeNull();
  });

  it("rounds the minutes of video down with the server's factor", () => {
    expect(planMinutes(plan("starter"), 500)).toBe(2);
    expect(planMinutes(free, 500)).toBe(0);
    expect(planMinutes(plan("starter"), 0)).toBeNull();
  });

  it("offers request access, not checkout, while nothing can be bought", () => {
    const starter = plan("starter");
    expect(isClosedBeta(catalog([starter], "fake"), starter, "month")).toBe(true);
    expect(isClosedBeta(catalog([starter]), starter, "month")).toBe(false);
    expect(isClosedBeta(catalog([starter]), starter, "year")).toBe(true);
    const draft = plan("draft", { is_draft: true });
    expect(isClosedBeta(catalog([draft]), draft, "month")).toBe(true);
    expect(isClosedBeta(catalog([free]), free, "month")).toBe(false);
  });

  it("lists only real prices as offers, none for a draft catalog", () => {
    const draft = plan("draft", { is_draft: true });
    expect(isDraftCatalog(catalog([draft, plan("starter")]))).toBe(true);
    expect(publicOffers(catalog([draft]))).toEqual([]);
    expect(publicOffers(catalog([plan("starter")]))).toEqual([
      { name: "starter", price: "12.00", priceCurrency: "USD", interval: "month" },
    ]);
  });

  it("compares only the entitlements some plan has", () => {
    expect(comparedRows([plan("starter"), free])).toEqual([
      "monthly_credits",
      "one_time_credits",
      "end_card",
    ]);
    expect(gigabytes(2147483648)).toBe(2);
  });
});
