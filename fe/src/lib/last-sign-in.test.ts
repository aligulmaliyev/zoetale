import { describe, expect, it } from "vitest";

import { parseLastSignIn } from "@/lib/last-sign-in";

describe("parseLastSignIn", () => {
  it("reads the method and email the backend wrote", () => {
    expect(
      parseLastSignIn("theme=dark; last_sign_in=google%3Aana%40example.com; locale=en"),
    ).toEqual({ method: "google", email: "ana@example.com" });
  });

  it("reads the production cookie name", () => {
    expect(parseLastSignIn("__Host-last_sign_in=google%3Aana%40example.com")).toEqual({
      method: "google",
      email: "ana@example.com",
    });
  });

  it("ignores a missing, unknown, or broken value", () => {
    expect(parseLastSignIn("")).toBeNull();
    expect(parseLastSignIn("theme=dark")).toBeNull();
    expect(parseLastSignIn("last_sign_in=apple%3Aana%40example.com")).toBeNull();
    expect(parseLastSignIn("last_sign_in=google%3A")).toBeNull();
    expect(parseLastSignIn("last_sign_in=%E0%A4%A")).toBeNull();
    expect(parseLastSignIn("not_last_sign_in=google%3Aana%40example.com")).toBeNull();
  });
});
