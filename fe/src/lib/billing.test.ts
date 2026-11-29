import { describe, expect, it } from "vitest";

import type { PlanPriceRead, PlanRead, SubscriptionRead } from "@/lib/api-client";
import {
  entitlementNumber,
  formatPlanPrice,
  localized,
  paidPlans,
  priceFor,
  subscriptionState,
  yearlySavingPercent,
} from "@/lib/billing";

function price(id: string, interval: "month" | "year", amount: string): PlanPriceRead {
  return { id, interval, amount_usd: amount, currency: "USD", is_available: true };
}

function plan(code: string, month: string | null, year: string | null): PlanRead {
  return {
    id: code,
    code,
    name: { en: code, az: `${code}-az` },
    description: {},
    is_draft: false,
    entitlements: { monthly_credits: 1200 },
    prices: [
      ...(month ? [price(`${code}-m`, "month", month)] : []),
      ...(year ? [price(`${code}-y`, "year", year)] : []),
    ],
  };
}

const SUBSCRIPTION: SubscriptionRead = {
  id: "s",
  status: "active",
  plan_code: "starter",
  interval: "month",
  amount_usd: "12.00",
  current_period_start: "2026-11-01T00:00:00Z",
  current_period_end: "2026-12-01T00:00:00Z",
  cancel_at_period_end: false,
  scheduled_plan_code: null,
  scheduled_interval: null,
  past_due_since: null,
  grace_ends_at: null,
};

describe("billing", () => {
  it("formats a plan's price in its language", () => {
    expect(formatPlanPrice("12.00", "USD", "en")).toBe("$12");
    expect(formatPlanPrice("12.5", "USD", "en")).toBe("$12.50");
    expect(formatPlanPrice("12.5", "USD", "az")).toBe("$12,50");
    expect(formatPlanPrice("10", "EUR", "en")).toBe("10 EUR");
  });

  it("finds prices, savings, and entitlements", () => {
    const starter = plan("starter", "12.00", "120.00");
    expect(priceFor(starter, "year")?.id).toBe("starter-y");
    expect(yearlySavingPercent(starter)).toBe(17);
    expect(yearlySavingPercent(plan("monthly", "12", null))).toBe(0);
    expect(entitlementNumber(starter.entitlements, "monthly_credits")).toBe(1200);
    expect(entitlementNumber(starter.entitlements, "priority")).toBeNull();
  });

  it("lists only the plans that are sold", () => {
    const free = plan("free", null, null);
    expect(paidPlans([free, plan("starter", "12", "120")]).map((item) => item.code)).toEqual([
      "starter",
    ]);
  });

  it("says what a subscription is doing", () => {
    expect(subscriptionState(SUBSCRIPTION)).toBe("active");
    expect(subscriptionState({ ...SUBSCRIPTION, cancel_at_period_end: true })).toBe("ending");
    expect(subscriptionState({ ...SUBSCRIPTION, status: "past_due" })).toBe("past_due");
    expect(subscriptionState({ ...SUBSCRIPTION, scheduled_plan_code: "creator" })).toBe("changing");
    expect(subscriptionState({ ...SUBSCRIPTION, status: "canceled" })).toBe("canceled");
  });

  it("picks a name in the interface language", () => {
    expect(localized({ en: "Starter", az: "Başlanğıc" }, "az")).toBe("Başlanğıc");
    expect(localized({ en: "Starter" }, "az")).toBe("Starter");
    expect(localized(null, "en")).toBe("");
  });
});
