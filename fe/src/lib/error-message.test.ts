import { describe, expect, it } from "vitest";

import { en } from "@/i18n/messages/en";
import { ApiError } from "@/lib/api-client";
import { isNetworkError, toReadableError } from "@/lib/error-message";

describe("toReadableError", () => {
  it("keeps the server's explanation of a conflict, under a short title", () => {
    const error = new ApiError(409, "invalid_transition", "Wait for the image to finish.");
    expect(toReadableError(error, en)).toEqual({
      title: "This action isn't possible right now",
      message: "Wait for the image to finish.",
    });
  });

  it("explains a full storage quota from its numbers", () => {
    const error = new ApiError(409, "storage_quota_exceeded", "Storage quota exceeded.", {
      used_bytes: 10_737_418_240,
      limit_bytes: 10_737_418_240,
    });
    expect(toReadableError(error, en)).toEqual({
      title: "Storage full",
      message: "You are using 10 GB of your 10 GB. Free up space, then try again.",
    });
    const bare = new ApiError(409, "storage_quota_exceeded", "Storage quota exceeded.");
    expect(toReadableError(bare, en).message).toBe(
      "Your storage is full. Free up space, then try again.",
    );
  });

  it("explains a missing item", () => {
    expect(toReadableError(new ApiError(404, "not_found", "Scene not found"), en).message).toBe(
      "This item no longer exists. It may have been deleted.",
    );
  });

  it("does not show raw validation details", () => {
    const error = new ApiError(422, "validation_error", "body.title: field required");
    expect(toReadableError(error, en).message).toBe(
      "Some values are invalid. Check the form and try again.",
    );
  });

  it("never shows a server error's text", () => {
    const described = toReadableError(new ApiError(500, "internal_error", "Traceback ..."), en);
    expect(described.title).toBe("Something went wrong on our side");
    expect(described.message).not.toContain("Traceback");
  });

  it("explains that the server cannot be reached", () => {
    const error = new TypeError("Failed to fetch");
    expect(isNetworkError(error)).toBe(true);
    expect(toReadableError(error, en).title).toBe("Can't reach Zoetale");
  });

  it("never shows an empty message", () => {
    expect(toReadableError("boom", en).message).toBe("Try again in a moment.");
  });
});
