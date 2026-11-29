import { describe, expect, it } from "vitest";

import {
  isBillingDepleted,
  isHighDemand,
  isImageBlocked,
  isQuotaExceeded,
  nextQuotaReset,
} from "./quota";

const VEO_429 =
  "Veo rejected the request: Gemini HTTP 429: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details.'}}";

describe("quota helpers", () => {
  it("recognises Google's quota refusal and nothing else", () => {
    expect(isQuotaExceeded(VEO_429)).toBe(true);
    expect(isQuotaExceeded("Gemini HTTP 429: You exceeded your current quota.")).toBe(true);
    expect(isQuotaExceeded("Blocked by Veo safety filter (audio).")).toBe(false);
    expect(isQuotaExceeded("Took 429 seconds and timed out.")).toBe(false);
    expect(isQuotaExceeded(null)).toBe(false);
  });

  it("recognises an image Gemini refused to draw", () => {
    expect(
      isImageBlocked(
        "Gemini HTTP 400: Error code: 400 - {'error': {'message': 'Image generation blocked for unspecified reasons. Please modify your input and retry.'}}",
      ),
    ).toBe(true);
    expect(isImageBlocked("Gemini returned no image.")).toBe(true);
    expect(isImageBlocked("Gemini HTTP 500: internal error")).toBe(false);
    expect(isImageBlocked(null)).toBe(false);
  });

  it("recognises an overloaded model", () => {
    expect(
      isHighDemand(
        "Veo failed: This model is currently experiencing high demand. Spikes in demand are usually temporary.",
      ),
    ).toBe(true);
    expect(isHighDemand("Gemini HTTP 503: 503 UNAVAILABLE.")).toBe(true);
    expect(isHighDemand(VEO_429)).toBe(false);
    expect(isHighDemand(null)).toBe(false);
  });

  it("recognises an empty prepaid Gemini balance (HTTP 402)", () => {
    expect(
      isBillingDepleted(
        "Gemini billing (HTTP 402, gemini_billing): Your prepayment credits are depleted.",
      ),
    ).toBe(true);
    expect(isBillingDepleted("402 Payment Required: prepayment credits are depleted")).toBe(true);
    expect(isBillingDepleted(VEO_429)).toBe(false);
    expect(isBillingDepleted("Gemini HTTP 503: 503 UNAVAILABLE.")).toBe(false);
    expect(isBillingDepleted(null)).toBe(false);
  });

  it("finds the next midnight Pacific time", () => {
    // 22:51 on 4 October in California (PDT, UTC-7) is 05:51 UTC, 09:51 in Baku.
    expect(nextQuotaReset(new Date("2026-10-05T05:51:00Z")).toISOString()).toBe(
      "2026-10-05T07:00:00.000Z",
    );
    // Just after midnight: the next reset is a full day later.
    expect(nextQuotaReset(new Date("2026-10-05T07:00:30Z")).toISOString()).toBe(
      "2026-10-06T07:00:00.000Z",
    );
    // Winter time (PST, UTC-8).
    expect(nextQuotaReset(new Date("2026-12-10T12:00:00Z")).toISOString()).toBe(
      "2026-12-11T08:00:00.000Z",
    );
  });
});
