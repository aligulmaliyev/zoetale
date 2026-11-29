import { describe, expect, it } from "vitest";

import { availableActions } from "@/components/pages/ops/subscription-detail-page";
import { refundableUsd } from "@/components/pages/ops/transactions-page";
import { userFiltersFrom } from "@/components/pages/users-page";

describe("subscription actions", () => {
  it("offers nothing for a canceled subscription", () => {
    expect(availableActions({ status: "canceled", cancel_at_period_end: false })).toEqual([]);
  });

  it("offers unpause or cancel for a paused one", () => {
    expect(availableActions({ status: "paused", cancel_at_period_end: false })).toEqual([
      "unpause",
      "cancel_now",
    ]);
  });

  it("offers resume instead of cancel at the end once that is scheduled", () => {
    const actions = availableActions({ status: "active", cancel_at_period_end: true });
    expect(actions).toContain("resume");
    expect(actions).not.toContain("cancel_at_period_end");
  });
});

describe("refundableUsd", () => {
  it("is the amount less what was refunded, never below zero", () => {
    expect(refundableUsd({ amount_usd: "19.00", refunded_usd: "5.50" })).toBe(13.5);
    expect(refundableUsd({ amount_usd: "10.00", refunded_usd: "10.00" })).toBe(0);
  });
});

describe("userFiltersFrom", () => {
  it("keeps only the known, non-empty filters", () => {
    const params = new URLSearchParams("plan=pro&tag=&status=disabled&q=ali&other=1");
    expect(userFiltersFrom(params)).toEqual({ plan: "pro", status: "disabled" });
  });
});
