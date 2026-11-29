import { describe, expect, it } from "vitest";

import type { ContentStatus, SceneRead } from "@/lib/api-client";
import { makeAudio, makeScene } from "@/test/fixtures";

import {
  formatDuration,
  isNarratorGenderDifferent,
  needsAudio,
  playAllQueue,
  totalDurationMs,
  voiceLabel,
} from "./voiceover";

describe("voiceLabel", () => {
  it("shows the name with its description, and the gender when known", () => {
    expect(voiceLabel({ friendly_name: "Kore (Firm)", gender: null })).toBe("Kore (Firm)");
    expect(voiceLabel({ friendly_name: "Kore (Firm)", gender: "Female" })).toBe(
      "Kore (Firm) · Female",
    );
  });
});

function scene(number: number, status: ContentStatus | null, fileUrl?: string | null): SceneRead {
  const id = `scene-${number}`;
  return makeScene({
    id,
    current_audio:
      status === null
        ? null
        : makeAudio({
            id: `audio-${number}`,
            scene_id: id,
            status,
            duration_ms: number * 1000,
            ...(fileUrl !== undefined && { file_url: fileUrl }),
          }),
  });
}

describe("needsAudio", () => {
  it("mirrors the backend: none, draft, or failed audio", () => {
    expect(needsAudio(scene(1, null))).toBe(true);
    expect(needsAudio(scene(1, "draft"))).toBe(true);
    expect(needsAudio(scene(1, "failed"))).toBe(true);
    expect(needsAudio(scene(1, "generating"))).toBe(false);
    expect(needsAudio(scene(1, "pending_approval"))).toBe(false);
    expect(needsAudio(scene(1, "approved"))).toBe(false);
  });
});

describe("playAllQueue", () => {
  it("keeps reviewable and approved audio with a file, in order, with scene numbers", () => {
    const scenes = [
      scene(1, "approved"),
      scene(2, null),
      scene(3, "pending_approval"),
      scene(4, "generating", null),
      scene(5, "draft"),
      scene(6, "failed", null),
      scene(7, "pending_approval", null),
    ];

    expect(playAllQueue(scenes)).toEqual([
      {
        sceneId: "scene-1",
        sceneNumber: 1,
        fileUrl: "/assets/audio/audio-1/file?v=1",
        durationMs: 1000,
      },
      {
        sceneId: "scene-3",
        sceneNumber: 3,
        fileUrl: "/assets/audio/audio-3/file?v=1",
        durationMs: 3000,
      },
    ]);
  });
});

describe("totalDurationMs", () => {
  it("adds known durations and ignores unknown ones", () => {
    expect(totalDurationMs([{ durationMs: 1500 }, { durationMs: null }, { durationMs: 500 }])).toBe(
      2000,
    );
    expect(totalDurationMs([])).toBe(0);
  });
});

describe("formatDuration", () => {
  it("formats m:ss rounded to whole seconds", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(7400)).toBe("0:07");
    expect(formatDuration(65_500)).toBe("1:06");
    expect(formatDuration(600_000)).toBe("10:00");
  });
});

describe("isNarratorGenderDifferent", () => {
  const voices = [
    { short_name: "Puck", gender: "male" },
    { short_name: "Kore", gender: "Female" },
    { short_name: "Zephyr", gender: "female" },
    { short_name: "Mystery", gender: null },
  ];

  it("is true only when both genders are known and differ", () => {
    expect(isNarratorGenderDifferent(voices, "Puck", "Kore")).toBe(true);
    expect(isNarratorGenderDifferent(voices, "Kore", "Zephyr")).toBe(false);
    expect(isNarratorGenderDifferent(voices, "Puck", "Mystery")).toBe(false);
    expect(isNarratorGenderDifferent(voices, "Puck", "Unknown")).toBe(false);
    expect(isNarratorGenderDifferent(voices, "Puck", null)).toBe(false);
  });
});
