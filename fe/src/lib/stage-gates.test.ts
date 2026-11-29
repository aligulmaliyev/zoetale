import { describe, expect, it } from "vitest";

import { makeClip, makeImage, makeProject, makeScene } from "@/test/fixtures";

import { isStageBefore, isStageComplete } from "./stage-gates";

describe("stage gates", () => {
  it("orders stages", () => {
    expect(isStageBefore("script", "voiceover")).toBe(true);
    expect(isStageBefore("voiceover", "voiceover")).toBe(false);
    expect(isStageBefore("completed", "render")).toBe(false);
  });

  it("mirrors the backend gates", () => {
    const approvedImage = makeImage({ id: "image-1", scene_id: "scene-1", status: "approved" });
    const project = makeProject({
      scenes: [
        makeScene({ id: "scene-1", script_status: "approved", current_image: approvedImage }),
      ],
    });

    expect(isStageComplete(project, "script")).toBe(true);
    expect(isStageComplete(project, "storyboard")).toBe(true);
    expect(isStageComplete(project, "voiceover")).toBe(false);
    expect(isStageComplete(project, "render")).toBe(false);
    expect(isStageComplete(makeProject({ scenes: [] }), "script")).toBe(false);
  });

  it("needs every clip approved to leave the Animation stage", () => {
    const clip = (status: "approved" | "pending_approval") =>
      makeClip({ id: `clip-${status}`, scene_id: "scene-1", status });
    const approved = makeProject({
      scenes: [makeScene({ id: "scene-1", current_clip: clip("approved") })],
    });
    const inReview = makeProject({
      scenes: [makeScene({ id: "scene-1", current_clip: clip("pending_approval") })],
    });

    expect(isStageBefore("voiceover", "animation")).toBe(true);
    expect(isStageBefore("animation", "render")).toBe(true);
    expect(isStageComplete(approved, "animation")).toBe(true);
    expect(isStageComplete(inReview, "animation")).toBe(false);
  });
});
