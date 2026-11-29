import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api-client";
import { changedInputs, sendsImageToDraft } from "@/lib/version-reuse";

describe("changedInputs", () => {
  it("reads the changed inputs of a reuse refusal, known codes only", () => {
    const error = new ApiError(409, "inputs_changed", "Changed", {
      changed: ["image_prompt", "voice", "something_new"],
      asset_id: "a1",
    });
    expect(changedInputs(error)).toEqual(["image_prompt", "voice"]);
  });

  it("gives an empty list without details", () => {
    expect(changedInputs(new ApiError(409, "inputs_changed", "Changed"))).toEqual([]);
  });

  it("ignores every other error", () => {
    expect(changedInputs(new ApiError(409, "invalid_transition", "No"))).toBeNull();
    expect(changedInputs(new Error("boom"))).toBeNull();
  });
});

describe("sendsImageToDraft", () => {
  it("asks only for an approved or waiting image", () => {
    expect(sendsImageToDraft({ current_image: { status: "approved" } })).toBe(true);
    expect(sendsImageToDraft({ current_image: { status: "pending_approval" } })).toBe(true);
    expect(sendsImageToDraft({ current_image: { status: "draft" } })).toBe(false);
    expect(sendsImageToDraft({ current_image: null })).toBe(false);
  });
});
