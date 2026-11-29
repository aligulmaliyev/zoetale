import { describe, expect, it } from "vitest";

import type { RenderAssetRead } from "@/lib/api-client";
import { clipDurationMs, renderBlockers, renderState } from "@/lib/render";
import { makeAudio, makeClip, makeImage, makeProject, makeScene } from "@/test/fixtures";

function render(status: RenderAssetRead["status"], fileUrl: string | null): RenderAssetRead {
  return { status, file_url: fileUrl } as RenderAssetRead;
}

describe("clipDurationMs", () => {
  it("adds the padding and rounds to whole frames like the backend", () => {
    expect(clipDurationMs(5000)).toBeCloseTo(5300);
    expect(clipDurationMs(1234)).toBeCloseTo((46 * 1000) / 30);
  });
});

describe("renderState", () => {
  it.each([
    [null, "idle"],
    [render("generating", null), "rendering"],
    [render("pending_approval", "/f"), "ready"],
    [render("approved", "/f"), "approved"],
    [render("failed", null), "failed"],
    [render("draft", "/f"), "invalidated"],
    [render("draft", null), "idle"],
  ] as const)("%o -> %s", (asset, expected) => {
    expect(renderState(asset)).toBe(expected);
  });
});

describe("renderBlockers", () => {
  it("lists a scene whose clip is not approved", () => {
    const scene = makeScene({
      id: "scene-1",
      script_status: "approved",
      current_image: makeImage({ id: "image-1", scene_id: "scene-1", status: "approved" }),
      current_audio: makeAudio({ id: "audio-1", scene_id: "scene-1", status: "approved" }),
      current_clip: makeClip({ id: "clip-1", scene_id: "scene-1", status: "draft" }),
    });

    expect(renderBlockers(makeProject({ scenes: [scene] }))).toEqual([
      { sceneNumber: 1, item: "clip" },
    ]);
  });
});
