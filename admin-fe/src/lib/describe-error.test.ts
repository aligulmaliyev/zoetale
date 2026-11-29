import { describe, expect, it } from "vitest";

import { az } from "@/i18n/messages/az";
import { en } from "@/i18n/messages/en";
import { ApiError, NetworkError } from "@/lib/api-client";
import { describeError, retryDelaySeconds, type ErrorContext } from "@/lib/describe-error";

const ONLINE: ErrorContext = { locale: "en", isOnline: true, isDevelopment: false };
const AZ: ErrorContext = { ...ONLINE, locale: "az" };

describe("describeError", () => {
  it("tells offline from a server that cannot be reached", () => {
    const error = new NetworkError("GET /projects", new TypeError("Failed to fetch"));
    expect(describeError(error, en, { ...ONLINE, isOnline: false }).kind).toBe("offline");
    const unreachable = describeError(error, en, ONLINE);
    expect(unreachable.kind).toBe("unreachable");
    expect(unreachable.title).toBe("Can't reach the server");
    expect(unreachable.retriesByItself).toBe(true);
  });

  it("reads the proxy's plain 500 and a 502 as unreachable", () => {
    const plain = new ApiError(
      500,
      "http_error",
      "Request failed (500)",
      {},
      { hasEnvelope: false },
    );
    expect(describeError(plain, en, ONLINE).kind).toBe("unreachable");
    expect(describeError(new ApiError(502, "http_error", "x"), en, ONLINE).kind).toBe(
      "unreachable",
    );
  });

  it("adds the development hint only in development", () => {
    const error = new TypeError("Failed to fetch");
    expect(describeError(error, en, ONLINE).body).not.toContain(":8000");
    expect(describeError(error, en, { ...ONLINE, isDevelopment: true }).body).toContain(":8000");
  });

  it("never shows a server error's text, and keeps its id", () => {
    const error = new ApiError(500, "internal_error", "Something went wrong on our side.", {
      request_id: "a1b2c3d4e5f6",
    });
    const described = describeError(error, en, ONLINE);
    expect(described.kind).toBe("server");
    expect(described.requestId).toBe("a1b2c3d4e5f6");
    expect(described.actions).toEqual(["retry", "home"]);
    expect(describeError(error, az, AZ).title).toBe(az.errorStates.kinds.server.title);
  });

  it("waits as long as an unavailable server asks", () => {
    const error = new ApiError(503, "unavailable", "Busy.", {}, { retryAfterSeconds: 8 });
    const described = describeError(error, en, ONLINE);
    expect(described.kind).toBe("unavailable");
    expect(described.retryAfterSeconds).toBe(8);
    expect(described.retriesByItself).toBe(true);
  });

  it("explains a missing page with a way home", () => {
    const described = describeError(
      new ApiError(404, "not_found", "Project not found"),
      en,
      ONLINE,
    );
    expect(described.title).toBe("This page doesn't exist");
    expect(described.actions).toEqual(["home"]);
  });

  it("keeps a conflict's English reason apart in Azerbaijani", () => {
    const error = new ApiError(409, "invalid_transition", "Wait for the image to finish.");
    expect(describeError(error, en, ONLINE).body).toBe("Wait for the image to finish.");
    const inAz = describeError(error, az, AZ);
    expect(inAz.body).toBe(az.errorStates.kinds.conflict.body);
    expect(inAz.serverText).toBe("Wait for the image to finish.");
  });

  it("translates every known code in both languages", () => {
    for (const code of ["internal_error", "unavailable", "rate_limited", "validation_error"]) {
      const error = new ApiError(409, code, "English text.");
      const english = describeError(error, en, ONLINE);
      const azerbaijani = describeError(error, az, AZ);
      expect(english.title).not.toBe(azerbaijani.title);
      expect(azerbaijani.body).not.toContain("English text.");
      expect(azerbaijani.serverText ?? "").not.toBe(azerbaijani.body);
    }
  });

  it("says payments are off without retrying by itself (M48)", () => {
    const error = new ApiError(503, "billing_unavailable", "Payments are not open yet.");
    const described = describeError(error, en, ONLINE);
    expect(described.kind).toBe("billing_unavailable");
    expect(described.retriesByItself).toBe(false);
    expect(described.actions).toEqual([]);
    expect(describeError(error, az, AZ).title).not.toBe(described.title);
  });

  it("names Paddle's refusal apart from an unreachable server, with Paddle's reason (M52)", () => {
    const error = new ApiError(502, "billing_provider_error", "Paddle refused the request (400).");
    const english = describeError(error, en, ONLINE);
    const azerbaijani = describeError(error, az, AZ);

    expect(english.kind).toBe("billing_provider");
    expect(english.body).toBe("Paddle refused the request (400).");
    expect(azerbaijani.title).not.toBe(english.title);
    expect(azerbaijani.serverText).toBe("Paddle refused the request (400).");
  });

  it("sends an ended session to sign in", () => {
    expect(describeError(new ApiError(401, "not_signed_in", "x"), en, ONLINE).actions).toEqual([
      "signIn",
    ]);
  });

  it("shows the endpoint only in development", () => {
    const error = new ApiError(500, "internal_error", "x", {}, { endpoint: "GET /projects" });
    expect(describeError(error, en, ONLINE).debug).toBeNull();
    expect(describeError(error, en, { ...ONLINE, isDevelopment: true }).debug).toEqual({
      endpoint: "GET /projects",
      status: 500,
      code: "internal_error",
    });
  });
});

describe("retryDelaySeconds", () => {
  it("backs off 2, 4, 8, 16, then stays at 30", () => {
    expect([0, 1, 2, 3, 4, 5, 9].map(retryDelaySeconds)).toEqual([2, 4, 8, 16, 30, 30, 30]);
  });
});
