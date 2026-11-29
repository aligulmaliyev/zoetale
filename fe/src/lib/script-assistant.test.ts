import { describe, expect, it } from "vitest";

import { makeLine, makeScene } from "@/test/fixtures";

import { analyzeDuration, analyzeScript, estimateSceneMs } from "./script-assistant";

describe("analyzeScript", () => {
  it("finds missing narration, visual direction, and approval", () => {
    const result = analyzeScript(
      [
        makeScene({ id: "scene-1", narration: "", image_prompt: "", script_status: "draft" }),
        makeScene({ id: "scene-2", script_status: "approved" }),
      ],
      false,
    );

    expect(result).toEqual({
      missingContent: [0],
      missingVisuals: [0],
      pendingApproval: [0],
    });
  });

  it("checks dialogue lines for episodes", () => {
    const result = analyzeScript(
      [
        makeScene({ id: "scene-1", lines: [] }),
        makeScene({
          id: "scene-2",
          lines: [makeLine({ id: "line-1", scene_id: "scene-2", text: "Hello." })],
          script_status: "approved",
        }),
      ],
      true,
    );

    expect(result.missingContent).toEqual([0]);
    expect(result.missingVisuals).toEqual([]);
    expect(result.pendingApproval).toEqual([0]);
  });
});

describe("analyzeDuration", () => {
  it("estimates narration at 2.5 words per second and flags scenes too long for one clip", () => {
    const tenWords = "one two three four five six seven eight nine ten";
    const result = analyzeDuration(
      [
        makeScene({ id: "scene-1", narration: tenWords }),
        makeScene({ id: "scene-2", narration: `${tenWords} ${tenWords} ${tenWords}` }),
      ],
      false,
    );

    expect(result.sceneMs).toEqual([4000, 12000]);
    expect(result.totalMs).toBe(16000);
    expect(result.longScenes).toEqual([1]);
  });

  it("adds an episode's gaps between lines, longer when the speaker changes", () => {
    const scene = makeScene({
      id: "scene-1",
      narration: "",
      lines: [
        makeLine({
          id: "l1",
          scene_id: "scene-1",
          character_id: "a",
          text: "one two three four five",
        }),
        makeLine({ id: "l2", scene_id: "scene-1", character_id: "a", text: "six seven" }),
        makeLine({ id: "l3", scene_id: "scene-1", character_id: null, text: "eight nine ten" }),
      ],
    });

    // 10 words = 4 s, plus 350 ms (same speaker) and 550 ms (speaker change).
    expect(estimateSceneMs(scene, true)).toBe(4900);
  });

  it("keeps a scene within 6 s and flags one just past it", () => {
    const words = (count: number) =>
      Array.from({ length: count }, (_, index) => `w${index}`).join(" ");
    // 14 words = 5.6 s; with 0.3 s padding it is 5.9 s, within 6 s.
    expect(
      analyzeDuration([makeScene({ id: "s", narration: words(14) })], false).longScenes,
    ).toEqual([]);
    // 15 words = 6 s + 0.3 s: past the 6 s short shot.
    expect(
      analyzeDuration([makeScene({ id: "s", narration: words(15) })], false).longScenes,
    ).toEqual([0]);
  });
});
