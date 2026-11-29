import { describe, expect, it } from "vitest";

import type { ClipEstimateRead, VideoPricingRead } from "@/lib/api-client";
import {
  makeCharacter,
  makeClip,
  makeImage,
  makeLine,
  makeProject,
  makeScene,
} from "@/test/fixtures";

import {
  canGenerateAllClips,
  clipBlocker,
  clipSplitPoint,
  engineBlocker,
  needsCloserFraming,
  parseSpendingLimit,
  planLabel,
  speechWords,
  sceneSpeech,
} from "./video";

function estimate(scenes: ClipEstimateRead["scenes"]): ClipEstimateRead {
  return {
    provider: "runpod_wan",
    resolution: "720p",
    price_per_second_usd: 0.05,
    scenes,
    total_usd: scenes.reduce((sum, item) => sum + item.cost_usd, 0),
    ambience_total_usd: 0,
  };
}

function ready(id: string) {
  return makeScene({
    id,
    motion_prompt: "The lava flows.",
    current_image: makeImage({ id: `image-${id}`, scene_id: id, status: "approved" }),
  });
}

describe("video helpers", () => {
  it("labels a plan and its slow-down", () => {
    expect(planLabel([6], 1)).toBe("6 s");
    expect(planLabel([8, 6], 1)).toBe("8 s + 6 s");
    expect(planLabel([8], 1.03)).toBe("8 s, slowed 3 %");
  });

  it("says why AI video cannot be used: the role first, then this server", () => {
    const ai: VideoPricingRead["ai"] = {
      provider: "runpod_wan",
      model: "wan-test",
      basis: "compute",
      price_per_second_usd: 0.004,
      max_segment_seconds: 8,
      is_platform: true,
      is_allowed: true,
      unavailable_reason: null,
    };
    const pricing = (changes: Partial<VideoPricingRead["ai"]>): VideoPricingRead => ({
      ai: { ...ai, ...changes },
      lip_sync: null,
    });

    expect(engineBlocker(undefined)).toBeNull();
    expect(engineBlocker(pricing({}))).toBeNull();
    expect(engineBlocker(pricing({ is_allowed: false }))).toBe("not_allowed");
    expect(engineBlocker(pricing({ unavailable_reason: "No endpoint." }))).toBe("not_configured");
    expect(engineBlocker(pricing({ is_allowed: false, unavailable_reason: "No endpoint." }))).toBe(
      "not_allowed",
    );
  });

  it("says why a scene cannot be animated", () => {
    const plan = {
      scene_id: "s1",
      provider: "gemini" as const,
      sources: [],
      needed_ms: 5300,
      segment_seconds: [6],
      slowdown: 1,
      cost_usd: 0.3,
      problem: null,
    };

    expect(clipBlocker(makeScene({ id: "s1" }), plan)).toBe("image");
    expect(clipBlocker({ ...ready("s1"), motion_prompt: " " }, plan)).toBe("motion_prompt");
    expect(clipBlocker(ready("s1"), { ...plan, problem: "no_audio" })).toBe("audio");
    expect(clipBlocker(ready("s1"), { ...plan, problem: "scene_too_long" })).toBe("too_long");
    expect(
      clipBlocker(
        {
          ...ready("s1"),
          current_clip: makeClip({ id: "c1", scene_id: "s1", status: "generating" }),
        },
        plan,
      ),
    ).toBe("generating");
    expect(clipBlocker(ready("s1"), plan)).toBeNull();
  });

  it("allows generating all clips only when every missing one can be made", () => {
    const item = {
      scene_id: "s1",
      provider: "gemini" as const,
      sources: [],
      needed_ms: 5300,
      segment_seconds: [6],
      slowdown: 1,
      cost_usd: 0.3,
      problem: null,
    };

    expect(canGenerateAllClips([ready("s1")], estimate([item]))).toBe(true);
    expect(canGenerateAllClips([ready("s1")], estimate([]))).toBe(false);
    expect(canGenerateAllClips([makeScene({ id: "s1" })], estimate([item]))).toBe(false);
    expect(canGenerateAllClips([ready("s1")], undefined)).toBe(false);
  });

  it("shows a scene's narration, or its dialogue with speaker names", () => {
    const ada = makeCharacter({ id: "ada", name: "Ada" });
    const episode = makeProject({ format: "cartoon", cast: [ada] });
    const scene = makeScene({
      id: "s1",
      narration: "",
      lines: [
        makeLine({ id: "l1", scene_id: "s1", character_id: null, text: "Once upon a time." }),
        makeLine({ id: "l2", scene_id: "s1", character_id: "ada", text: "Hello!" }),
      ],
    });

    expect(sceneSpeech(makeProject(), makeScene({ id: "s2" }), "Narrator")).toBe("A narration.");
    expect(sceneSpeech(episode, scene, "Narrator")).toBe(
      "Narrator: Once upon a time.\nAda: Hello!",
    );
  });

  it("parses a spending limit", () => {
    expect(parseSpendingLimit("")).toBeNull();
    expect(parseSpendingLimit(" 25 ")).toBe(25);
    expect(parseSpendingLimit("1,250")).toBe(1250);
    expect(parseSpendingLimit("1.250")).toBe(1250);
    expect(parseSpendingLimit("12.50")).toBe("invalid");
    expect(parseSpendingLimit("-1")).toBe("invalid");
    expect(parseSpendingLimit("1.2345")).toBe("invalid");
    expect(parseSpendingLimit("ten")).toBe("invalid");
  });

  it("finds the words of a motion prompt that ask for speech", () => {
    expect(
      speechWords(
        "Günay speaks with a smile, Aydan chiming in; Nərmin speaking. A cozy conversation.",
      ),
    ).toEqual(["speaks", "chiming in", "speaking", "conversation"]);
    expect(speechWords("Murad delivers his line. Rauf is TALKING.")).toEqual([
      "delivers his line",
      "talking",
    ]);
    expect(speechWords("Her lips move softly; the curtains stir. A singer's poster.")).toEqual([]);
  });
});

describe("needsCloserFraming", () => {
  const hand = {
    code: "object_vanishes" as const,
    detail: "An unprompted hand suddenly enters the foreground.",
    severity: "major" as const,
    seconds: 4.2,
    frame_url: "/assets/clips/c/file?kind=review_frame&frame=5",
  };

  it("asks for a closer image only for a stray hand in a lip-sync clip", () => {
    const lipSync = { id: "c", scene_id: "s", provider: "runpod_talking_head" as const };
    expect(
      needsCloserFraming(
        makeClip({ ...lipSync, review: { can_use_clean_part: false, issues: [hand] } }),
      ),
    ).toBe(true);
    expect(
      needsCloserFraming(
        makeClip({
          ...lipSync,
          review: { can_use_clean_part: false, issues: [{ ...hand, code: "anatomy" }] },
        }),
      ),
    ).toBe(true);
    expect(
      needsCloserFraming(
        makeClip({
          ...lipSync,
          review: { can_use_clean_part: false, issues: [{ ...hand, detail: "The cup vanishes." }] },
        }),
      ),
    ).toBe(false);
    expect(
      needsCloserFraming(
        makeClip({ id: "c", scene_id: "s", review: { can_use_clean_part: false, issues: [hand] } }),
      ),
    ).toBe(false);
    expect(needsCloserFraming(null)).toBe(false);
  });
});

describe("clipSplitPoint", () => {
  it("splits a narration at the sentence end nearest the middle", () => {
    const narration = "One two. Three four five. Six.";
    const at = clipSplitPoint(makeScene({ id: "s", narration }), false);
    expect(narration.slice(0, at ?? 0)).toBe("One two. ");
  });

  it("falls back to the word nearest the middle with one sentence", () => {
    const narration = "one two three four";
    const at = clipSplitPoint(makeScene({ id: "s", narration }), false);
    expect(narration.slice(at ?? 0)).toBe("three four");
    expect(clipSplitPoint(makeScene({ id: "s", narration: "word" }), false)).toBeNull();
  });

  it("splits an episode scene at its middle line", () => {
    const lines = [1, 2, 3].map((n) => makeLine({ id: `l${n}`, scene_id: "s" }));
    expect(clipSplitPoint(makeScene({ id: "s", lines }), true)).toBe(1);
    expect(clipSplitPoint(makeScene({ id: "s", lines: lines.slice(0, 1) }), true)).toBeNull();
  });
});
