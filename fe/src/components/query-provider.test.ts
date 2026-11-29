import { describe, expect, it } from "vitest";

import { shouldRetryQuery } from "@/components/query-provider";
import { ApiError } from "@/lib/api-client";

describe("shouldRetryQuery", () => {
  it("never retries a 4xx answer", () => {
    expect(shouldRetryQuery(0, new ApiError(404, "not_found", "gone"))).toBe(false);
    expect(shouldRetryQuery(0, new ApiError(409, "invalid_transition", "busy"))).toBe(false);
  });

  it("retries network and server errors twice", () => {
    const networkError = new TypeError("Failed to fetch");
    expect(shouldRetryQuery(0, networkError)).toBe(true);
    expect(shouldRetryQuery(1, new ApiError(503, "http_error", "down"))).toBe(true);
    expect(shouldRetryQuery(2, networkError)).toBe(false);
  });
});
