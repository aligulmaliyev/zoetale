import { describe, expect, it } from "vitest";

import { clipDurationMs } from "@/lib/render";
import {
  FALLBACK_SCENE_MS,
  NARRATOR_LANE,
  formatTimecode,
  projectTimeline,
  rulerTicks,
} from "@/lib/timeline";
import {
  makeAudio,
  makeClip,
  makeLine,
  makeLineAudio,
  makeProject,
  makeScene,
} from "@/test/fixtures";

describe("projectTimeline", () => {
  it("places narration scenes one after the other at the render's length", () => {
    const first = makeScene({
      id: "s1",
      current_audio: makeAudio({ id: "a1", scene_id: "s1", duration_ms: 5000, status: "approved" }),
    });
    const second = makeScene({ id: "s2" });
    const timeline = projectTimeline(makeProject({ scenes: [first, second] }), (id) =>
      id === "s2" ? 6300 : null,
    );

    expect(timeline.scenes.map((scene) => [scene.startMs, scene.durationMs])).toEqual([
      [0, clipDurationMs(5000)],
      [clipDurationMs(5000), 6300],
    ]);
    expect(timeline.totalMs).toBeCloseTo(clipDurationMs(5000) + 6300);
    expect(timeline.scenes[0].voices).toEqual([
      {
        lane: NARRATOR_LANE,
        offsetMs: 0,
        durationMs: 5000,
        isApproved: true,
        subtitleUrl: "/assets/audio/a1/file?kind=subtitle&v=1",
      },
    ]);
    expect(timeline.voiceLanes).toEqual([NARRATOR_LANE]);
  });

  it("falls back to the clip's length, then a fixed length", () => {
    const withClip = makeScene({
      id: "s1",
      current_clip: makeClip({ id: "c1", scene_id: "s1", duration_ms: 8000 }),
    });
    const empty = makeScene({ id: "s2" });
    const timeline = projectTimeline(makeProject({ scenes: [withClip, empty] }));

    expect(timeline.scenes.map((scene) => scene.durationMs)).toEqual([8000, FALLBACK_SCENE_MS]);
  });

  it("lays episode lines out with the render's gaps, one lane per speaker", () => {
    const lines = [
      makeLine({
        id: "l1",
        scene_id: "s1",
        character_id: "mira",
        current_audio: makeLineAudio({ id: "la1", line_id: "l1", duration_ms: 1000 }),
      }),
      makeLine({
        id: "l2",
        scene_id: "s1",
        position: 1,
        character_id: null,
        current_audio: makeLineAudio({
          id: "la2",
          line_id: "l2",
          duration_ms: 2000,
          status: "approved",
        }),
      }),
    ];
    const scene = makeScene({ id: "s1", lines });
    const timeline = projectTimeline(
      makeProject({ format: "cartoon", series_id: "series", scenes: [scene] }),
    );

    expect(timeline.scenes[0].voices).toEqual([
      { lane: "mira", offsetMs: 0, durationMs: 1000, isApproved: false, subtitleUrl: null },
      {
        lane: NARRATOR_LANE,
        offsetMs: 1550,
        durationMs: 2000,
        isApproved: true,
        subtitleUrl: null,
      },
    ]);
    expect(timeline.scenes[0].durationMs).toBeCloseTo(clipDurationMs(3550));
    expect(timeline.voiceLanes).toEqual([NARRATOR_LANE, "mira"]);
  });

  it("marks a finished clip that went back to draft as stale, and kept ambience", () => {
    const scene = makeScene({
      id: "s1",
      ambient_mode: "keep",
      current_clip: makeClip({
        id: "c1",
        scene_id: "s1",
        status: "draft",
        ambience_url: "/assets/clips/c1/file?kind=ambience",
      }),
    });
    const [item] = projectTimeline(makeProject({ scenes: [scene] })).scenes;

    expect(item.isClipStale).toBe(true);
    expect(item.hasAmbience).toBe(true);
  });
});

describe("rulerTicks", () => {
  it("picks the smallest round step with at most eight marks", () => {
    expect(rulerTicks(25_000)).toEqual([0, 5000, 10_000, 15_000, 20_000, 25_000]);
    expect(rulerTicks(7_400)).toEqual([0, 1000, 2000, 3000, 4000, 5000, 6000, 7000]);
    expect(rulerTicks(0)).toEqual([0]);
  });
});

describe("formatTimecode", () => {
  it("shows minutes and seconds", () => {
    expect(formatTimecode(7_400)).toBe("00:07");
    expect(formatTimecode(760_000)).toBe("12:40");
  });
});
