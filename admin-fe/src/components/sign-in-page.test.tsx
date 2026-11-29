import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { codeDigits, safeNextPath, SignInError, signInErrorCode } from "@/components/sign-in-page";
import { ApiError } from "@/lib/api-client";

describe("SignInError", () => {
  it("says the email or password is incorrect, whatever the reason", () => {
    render(<SignInError code="invalid_credentials" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Email or password is incorrect.");
  });

  it("asks to sign in again when the code step took too long", () => {
    render(<SignInError code="challenge_expired" />);
    expect(screen.getByRole("alert")).toHaveTextContent("That took too long. Sign in again.");
  });

  it("says “No access” for someone who is not an admin", () => {
    render(<SignInError code="no_access" />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "No access. This panel is only for Zoetale admins.",
    );
  });

  it("shows a generic message for a code it does not know", () => {
    render(<SignInError code="something_else" />);
    expect(screen.getByRole("alert")).toHaveTextContent("You could not be signed in.");
  });
});

describe("signInErrorCode", () => {
  it("reads the server's codes, and a refusal's reason", () => {
    expect(signInErrorCode(new ApiError(401, "invalid_code", "x"))).toBe("invalid_code");
    expect(signInErrorCode(new ApiError(429, "rate_limited", "x"))).toBe("rate_limited");
    expect(signInErrorCode(new ApiError(403, "forbidden", "x", { reason: "no_access" }))).toBe(
      "no_access",
    );
    expect(signInErrorCode(new ApiError(500, "internal_error", "x"))).toBeNull();
    expect(signInErrorCode(new TypeError("offline"))).toBeNull();
  });
});

describe("codeDigits", () => {
  it("keeps a pasted code's six digits", () => {
    expect(codeDigits("123 456")).toBe("123456");
    expect(codeDigits("123-456")).toBe("123456");
    expect(codeDigits(" 1234567 ")).toBe("123456");
    expect(codeDigits("abc")).toBe("");
  });
});

describe("safeNextPath", () => {
  it("follows only paths of this panel", () => {
    expect(safeNextPath("/users/1")).toBe("/users/1");
    expect(safeNextPath("//evil.example")).toBe("/");
    expect(safeNextPath("https://evil.example")).toBe("/");
    expect(safeNextPath("/sign-in?next=/")).toBe("/");
    expect(safeNextPath(null)).toBe("/");
  });
});
