import { describe, expect, it } from "vitest";

import { makeAudio, makeClip, makeImage, makeProject, makeScene } from "@/test/fixtures";

import { previewSequence, sequenceLengthMs, shotOffsets } from "./full-preview";

const project = makeProject({
  stage: "render",
  scenes: [
    makeScene({
      id: "s1",
      narration: "First.",
      current_image: makeImage({ id: "i1", scene_id: "s1", status: "approved" }),
      current_audio: makeAudio({ id: "a1", scene_id: "s1", status: "approved", duration_ms: 5000 }),
      current_clip: makeClip({ id: "c1", scene_id: "s1", status: "approved" }),
    }),
    makeScene({
      id: "s2",
      position: 1,
      current_audio: makeAudio({ id: "a2", scene_id: "s2", status: "pending_approval" }),
      current_clip: makeClip({ id: "c2", scene_id: "s2", status: "approved" }),
    }),
    makeScene({
      id: "s3",
      position: 2,
      narration: "Third.",
      current_audio: makeAudio({ id: "a3", scene_id: "s3", status: "approved", duration_ms: 7000 }),
      current_clip: makeClip({ id: "c3", scene_id: "s3", status: "pending_approval" }),
    }),
  ],
});

describe("previewSequence", () => {
  it("keeps scenes with a finished clip and approved audio, in order", () => {
    const { shots, skipped } = previewSequence(project, null);

    expect(shots.map((shot) => [shot.sceneNumber, shot.caption])).toEqual([
      [1, "First."],
      [3, "Third."],
    ]);
    expect(skipped).toEqual([2]);
  });

  it("times shots one after another, each as long as the render's scene", () => {
    const { shots } = previewSequence(project, null);

    // Audio plus 300 ms padding, in whole frames at 30 fps.
    expect(shots.map((shot) => shot.plan.sceneMs)).toEqual([5300, 7300]);
    expect(shotOffsets(shots)).toEqual([0, 5300]);
    expect(sequenceLengthMs(shots)).toBe(12600);
  });
});
