import { describe, expect, it } from "vitest";

import type { ContentStatus, SceneRead } from "@/lib/api-client";
import { makeImage, makeScene } from "@/test/fixtures";

import {
  canRestoreVersion,
  canSkipReference,
  referenceFlowState,
  wasMadeFromOtherPrompt,
} from "./storyboard";

function scene(index: number, imageStatus: ContentStatus | null): SceneRead {
  const id = `scene-${index + 1}`;
  return makeScene({
    id,
    position: index,
    script_status: "approved",
    current_image:
      imageStatus === null
        ? null
        : makeImage({ id: `image-${id}`, scene_id: id, status: imageStatus }),
  });
}

describe("referenceFlowState", () => {
  it.each<[ContentStatus | null, string]>([
    [null, "needs_reference"],
    ["draft", "needs_reference"],
    ["failed", "needs_reference"],
    ["generating", "reference_generating"],
    ["pending_approval", "reference_pending"],
  ])("scene 1 image %s -> %s", (status, kind) => {
    expect(referenceFlowState([scene(0, status), scene(1, null)]).kind).toBe(kind);
  });

  it("counts the remaining scenes lacking an image once scene 1 is approved", () => {
    const scenes = [
      scene(0, "approved"),
      scene(1, null),
      scene(2, "failed"),
      scene(3, "draft"),
      scene(4, "generating"),
      scene(5, "pending_approval"),
    ];
    expect(referenceFlowState(scenes)).toEqual({ kind: "ready_for_rest", remainingCount: 3 });
  });

  it("has nothing left to queue when every other scene has an image", () => {
    expect(referenceFlowState([scene(0, "approved"), scene(1, "generating")]).kind).toBe(
      "all_queued",
    );
  });

  it("has no flow without scenes", () => {
    expect(referenceFlowState([]).kind).toBe("no_scenes");
  });
});

describe("canSkipReference", () => {
  it("is offered before step 2 while another scene lacks an image", () => {
    expect(canSkipReference([scene(0, null), scene(1, null)])).toBe(true);
    expect(canSkipReference([scene(0, "pending_approval"), scene(1, "failed")])).toBe(true);
  });

  it("is not offered once scene 1 is approved or when only scene 1 lacks an image", () => {
    expect(canSkipReference([scene(0, "approved"), scene(1, null)])).toBe(false);
    expect(canSkipReference([scene(0, null), scene(1, "approved")])).toBe(false);
  });
});

describe("image versions", () => {
  it("restores only older finished drafts", () => {
    const base = { id: "image-1", scene_id: "scene-1" };
    expect(canRestoreVersion(makeImage({ ...base, is_current: false, status: "draft" }))).toBe(
      true,
    );
    expect(canRestoreVersion(makeImage({ ...base, is_current: true, status: "draft" }))).toBe(
      false,
    );
    expect(
      canRestoreVersion(makeImage({ ...base, is_current: false, status: "draft", file_url: null })),
    ).toBe(false);
    expect(canRestoreVersion(makeImage({ ...base, is_current: false, status: "failed" }))).toBe(
      false,
    );
  });

  it("detects a version made from another prompt", () => {
    const image = makeImage({
      id: "image-1",
      scene_id: "scene-1",
      prompt_snapshot: "Style: ink\n\nScene: A red fox\n\nNo text.",
    });
    expect(wasMadeFromOtherPrompt(image, " A red fox ")).toBe(false);
    expect(wasMadeFromOtherPrompt(image, "A blue whale")).toBe(true);
  });
});
