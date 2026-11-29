import { describe, expect, it } from "vitest";

import {
  makeAudio,
  makeClip,
  makeImage,
  makeLine,
  makeLineAudio,
  makeProject,
  makeScene,
} from "@/test/fixtures";

import { countPending, withPendingApproved } from "./pending";

const narration = makeProject({
  stage: "animation",
  scenes: [
    makeScene({
      id: "s1",
      current_image: makeImage({ id: "i1", scene_id: "s1", status: "pending_approval" }),
      current_audio: makeAudio({ id: "a1", scene_id: "s1", status: "approved" }),
      current_clip: makeClip({ id: "c1", scene_id: "s1", status: "pending_approval" }),
    }),
    makeScene({
      id: "s2",
      position: 1,
      current_image: makeImage({ id: "i2", scene_id: "s2", status: "generating" }),
      current_audio: makeAudio({ id: "a2", scene_id: "s2", status: "pending_approval" }),
    }),
  ],
});

const episode = makeProject({
  format: "cartoon",
  stage: "voiceover",
  scenes: [
    makeScene({
      id: "s1",
      narration: "",
      lines: [
        makeLine({
          id: "l1",
          scene_id: "s1",
          current_audio: makeLineAudio({ id: "la1", line_id: "l1" }),
        }),
        makeLine({
          id: "l2",
          scene_id: "s1",
          current_audio: makeLineAudio({ id: "la2", line_id: "l2", status: "approved" }),
        }),
        makeLine({ id: "l3", scene_id: "s1" }),
      ],
    }),
  ],
});

describe("countPending", () => {
  it("counts what waits for review, per kind", () => {
    expect(countPending(narration, "images")).toBe(1);
    expect(countPending(narration, "audio")).toBe(1);
    expect(countPending(narration, "clips")).toBe(1);
  });

  it("counts an episode's line audio, not scene audio", () => {
    expect(countPending(episode, "audio")).toBe(1);
  });
});

describe("withPendingApproved", () => {
  it("approves only what waited, of that kind", () => {
    const next = withPendingApproved(narration, "images");
    expect(next.scenes.map((scene) => scene.current_image?.status)).toEqual([
      "approved",
      "generating",
    ]);
    expect(next.scenes[0].current_clip?.status).toBe("pending_approval");
    expect(countPending(withPendingApproved(narration, "clips"), "clips")).toBe(0);
  });

  it("approves an episode's waiting line audio", () => {
    const next = withPendingApproved(episode, "audio");
    expect(next.scenes[0].lines.map((line) => line.current_audio?.status ?? null)).toEqual([
      "approved",
      "approved",
      null,
    ]);
  });
});
