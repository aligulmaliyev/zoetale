import { describe, expect, it } from "vitest";

import { queryString, readCsrfToken } from "@/lib/api-client";

describe("readCsrfToken", () => {
  it("reads the admin session's token, never the studio's", () => {
    expect(readCsrfToken("csrf=studio; admin_csrf=panel")).toBe("panel");
    expect(readCsrfToken("csrf=studio")).toBeNull();
  });

  it("reads the production cookie name too", () => {
    expect(readCsrfToken("__Host-admin_csrf=secure%3Dtoken; theme=dark")).toBe("secure=token");
  });
});

describe("queryString", () => {
  it("keeps only the values that are set", () => {
    expect(queryString({ q: "", offset: 0, state: null })).toBe("?offset=0");
    expect(queryString({ q: "mira@example.com" })).toBe("?q=mira%40example.com");
    expect(queryString({})).toBe("");
  });
});
