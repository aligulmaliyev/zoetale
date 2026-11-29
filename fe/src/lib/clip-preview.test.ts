import { describe, expect, it } from "vitest";

import {
  makeAudio,
  makeClip,
  makeLine,
  makeLineAudio,
  makeProject,
  makeScene,
} from "@/test/fixtures";

import {
  DRIFT_TOLERANCE_MS,
  PreviewSync,
  activeSegmentIndex,
  ambienceGainDb,
  dbToGain,
  duckAmount,
  sceneAmbience,
  speechIntervals,
  clipLengthMs,
  clipTimeMs,
  previewPlan,
  sceneAudioSegments,
  type AmbienceMix,
  type AudioSegment,
  type MediaLike,
  type SpeechInterval,
} from "./clip-preview";

/** A media element that only records what the sync does to it. */
class FakeMedia implements MediaLike {
  currentTime = 0;
  playbackRate = 1;
  paused = true;
  plays = 0;

  play(): void {
    this.paused = false;
    this.plays += 1;
  }

  pause(): void {
    this.paused = true;
  }
}

function narration(durationMs: number): AudioSegment[] {
  return [{ fileUrl: "/voice.mp3", offsetMs: 0, durationMs }];
}

function setup(clipMs: number, audio: AudioSegment[]) {
  const plan = previewPlan(clipMs, audio);
  const video = new FakeMedia();
  const tracks = audio.map(() => new FakeMedia());
  return { plan, video, tracks, sync: new PreviewSync(plan, video, tracks) };
}

/** Let the (fake) clip play for `ms` of its own time at its playback rate. */
function advance(video: FakeMedia, tracks: FakeMedia[], ms: number): void {
  video.currentTime += (ms / 1000) * video.playbackRate;
  for (const track of tracks) {
    if (!track.paused) {
      track.currentTime += ms / 1000;
    }
  }
}

describe("previewPlan", () => {
  it("lasts the audio plus the render's padding, in whole frames", () => {
    expect(previewPlan(6000, narration(5000)).sceneMs).toBeCloseTo(5300);
    expect(previewPlan(6000, narration(4990)).sceneMs).toBeCloseTo(5300);
  });

  it("slows a clip shorter than the scene down to fill it, and cuts a longer one", () => {
    const short = previewPlan(8000, narration(8700));
    const long = previewPlan(6000, narration(3000));

    expect(short.slowdown).toBeCloseTo(9000 / 8000);
    expect(clipTimeMs(short, short.sceneMs)).toBeCloseTo(8000);
    expect(long.slowdown).toBe(1);
    expect(clipTimeMs(long, long.sceneMs)).toBeCloseTo(3300);
  });

  it("places an episode's lines with the render's gaps", () => {
    const scene = makeScene({
      id: "s1",
      lines: [
        makeLine({
          id: "l1",
          scene_id: "s1",
          character_id: "ada",
          current_audio: makeLineAudio({
            id: "a1",
            line_id: "l1",
            status: "approved",
            duration_ms: 1000,
          }),
        }),
        makeLine({
          id: "l2",
          scene_id: "s1",
          character_id: "ada",
          current_audio: makeLineAudio({
            id: "a2",
            line_id: "l2",
            status: "approved",
            duration_ms: 1500,
          }),
        }),
        makeLine({
          id: "l3",
          scene_id: "s1",
          character_id: null,
          current_audio: makeLineAudio({
            id: "a3",
            line_id: "l3",
            status: "approved",
            duration_ms: 500,
          }),
        }),
      ],
    });
    const segments = sceneAudioSegments(makeProject({ format: "cartoon" }), scene);

    // Same speaker: 350 ms; the narrator speaks next: 550 ms.
    expect(segments?.map((segment) => [segment.offsetMs, segment.durationMs])).toEqual([
      [0, 1000],
      [1350, 1500],
      [3400, 500],
    ]);
  });

  it("needs approved audio", () => {
    const pending = makeScene({
      id: "s1",
      current_audio: makeAudio({ id: "a1", scene_id: "s1", status: "pending_approval" }),
    });
    const approved = makeScene({
      id: "s1",
      current_audio: makeAudio({ id: "a1", scene_id: "s1", status: "approved", duration_ms: 4000 }),
    });

    expect(sceneAudioSegments(makeProject(), pending)).toBeNull();
    expect(sceneAudioSegments(makeProject(), approved)).toEqual([
      { fileUrl: "/assets/audio/a1/file?v=1", offsetMs: 0, durationMs: 4000 },
    ]);
  });

  it("uses the planned length of a clip not measured yet", () => {
    expect(
      clipLengthMs(
        makeClip({ id: "c1", scene_id: "s1", duration_ms: null, segment_seconds: [8, 6] }),
      ),
    ).toBe(14000);
    expect(clipLengthMs(makeClip({ id: "c1", scene_id: "s1", duration_ms: 5960 }))).toBe(5960);
  });
});

describe("PreviewSync", () => {
  it("starts both from the beginning, the clip at the render's speed", () => {
    const { video, tracks, sync } = setup(8000, narration(8700));

    sync.play();

    expect(sync.isPlaying).toBe(true);
    expect(video.paused).toBe(false);
    expect(tracks[0].paused).toBe(false);
    expect(video.currentTime).toBe(0);
    expect(tracks[0].currentTime).toBe(0);
    expect(video.playbackRate).toBeCloseTo(8000 / 9000);
  });

  it("pauses and resumes both together", () => {
    const { video, tracks, sync } = setup(6000, narration(5000));
    sync.play();
    advance(video, tracks, 1000);

    sync.pause();

    expect(video.paused).toBe(true);
    expect(tracks[0].paused).toBe(true);
    expect(sync.isPlaying).toBe(false);

    sync.play();

    expect(video.paused).toBe(false);
    expect(tracks[0].paused).toBe(false);
    expect(sync.positionMs).toBeCloseTo(1000);
    expect(tracks[0].currentTime).toBeCloseTo(1);
  });

  it("seeks both to the same scene time, accounting for the slowdown", () => {
    const { plan, video, tracks, sync } = setup(8000, narration(8700));

    sync.seek(4500);

    expect(video.currentTime).toBeCloseTo(4.5 / plan.slowdown);
    expect(tracks[0].currentTime).toBeCloseTo(4.5);
    expect(sync.positionMs).toBeCloseTo(4500);
    expect(tracks[0].paused).toBe(true);
  });

  it("keeps playing after a seek while playing", () => {
    const { video, tracks, sync } = setup(6000, narration(5000));
    sync.play();

    sync.seek(2000);

    expect(video.paused).toBe(false);
    expect(tracks[0].paused).toBe(false);
    expect(tracks[0].currentTime).toBeCloseTo(2);
  });

  it("pulls drifting audio back to the clip's time", () => {
    const { video, tracks, sync } = setup(6000, narration(5000));
    sync.play();
    advance(video, tracks, 1000);
    tracks[0].currentTime += (DRIFT_TOLERANCE_MS + 50) / 1000;

    sync.tick();

    expect(tracks[0].currentTime).toBeCloseTo(1);
  });

  it("leaves a small drift alone (no stutter)", () => {
    const { video, tracks, sync } = setup(6000, narration(5000));
    sync.play();
    advance(video, tracks, 1000);
    tracks[0].currentTime += 0.05;

    sync.tick();

    expect(tracks[0].currentTime).toBeCloseTo(1.05);
  });

  it("cuts a clip longer than the audio at the scene's end", () => {
    const { plan, video, tracks, sync } = setup(8000, narration(3000));
    sync.play();

    advance(video, tracks, 3000);
    sync.tick();
    // The padding after the voiceover is silence; the clip keeps playing.
    advance(video, tracks, 200);
    sync.tick();
    expect(tracks[0].paused).toBe(true);
    expect(video.paused).toBe(false);

    advance(video, tracks, 200);
    sync.tick();

    expect(sync.isEnded).toBe(true);
    expect(video.paused).toBe(true);
    expect(video.currentTime).toBeCloseTo(plan.sceneMs / 1000);
    expect(plan.sceneMs).toBeLessThan(8000);
  });

  it("slows a clip shorter than the audio and ends with it", () => {
    const { plan, video, tracks, sync } = setup(8000, narration(8700));
    sync.play();

    // 9 s of scene time pass while the slowed clip shows its 8 s.
    advance(video, tracks, plan.sceneMs - 100);
    sync.tick();
    expect(sync.isEnded).toBe(false);
    expect(tracks[0].currentTime).toBeCloseTo((plan.sceneMs - 100) / 1000, 1);

    sync.handleClipEnded();

    expect(sync.isEnded).toBe(true);
    expect(tracks[0].paused).toBe(true);
  });

  it("plays again from the start after the end", () => {
    const { video, tracks, sync } = setup(6000, narration(2000));
    sync.play();
    advance(video, tracks, 6000);
    sync.tick();
    expect(sync.isEnded).toBe(true);

    sync.play();

    expect(sync.positionMs).toBe(0);
    expect(tracks[0].currentTime).toBe(0);
    expect(tracks[0].paused).toBe(false);
  });

  it("switches between an episode's lines and stays silent in the gaps", () => {
    const lines: AudioSegment[] = [
      { fileUrl: "/l1.mp3", offsetMs: 0, durationMs: 1000 },
      { fileUrl: "/l2.mp3", offsetMs: 1550, durationMs: 1000 },
    ];
    const { plan, video, tracks, sync } = setup(4000, lines);
    sync.play();
    expect([tracks[0].paused, tracks[1].paused]).toEqual([false, true]);

    advance(video, tracks, 1200);
    sync.tick();
    expect(activeSegmentIndex(plan, 1200)).toBeNull();
    expect([tracks[0].paused, tracks[1].paused]).toEqual([true, true]);

    advance(video, tracks, 500);
    sync.tick();
    expect([tracks[0].paused, tracks[1].paused]).toEqual([true, false]);
    expect(tracks[1].currentTime).toBeCloseTo(0.15);

    sync.seek(500);
    expect([tracks[0].paused, tracks[1].paused]).toEqual([false, true]);
    expect(tracks[0].currentTime).toBeCloseTo(0.5);
  });

  it("pauses the other preview when one starts", () => {
    const first = setup(6000, narration(5000));
    const second = setup(6000, narration(5000));
    first.sync.play();

    second.sync.play();

    expect(first.sync.isPlaying).toBe(false);
    expect(first.video.paused).toBe(true);
    expect(first.tracks[0].paused).toBe(true);
    expect(second.sync.isPlaying).toBe(true);
  });
});

describe("ambience", () => {
  const mix: AmbienceMix = { levelDb: -18, duckDb: -10, rampMs: 150 };
  const intervals: SpeechInterval[] = [
    [1000, 2000],
    [2100, 2500],
  ];

  // The same vectors as backend/tests/unit/test_ambience_mix.py: preview = render.
  it.each([
    [0, -18],
    [850, -18],
    [925, -23],
    [1000, -28],
    [1500, -28],
    [2050, -24.666667],
    [2500, -28],
    [2575, -23],
    [2650, -18],
    [4000, -18],
  ])("at %i ms the gain is %f dB", (timeMs, gainDb) => {
    expect(ambienceGainDb(timeMs, intervals, mix)).toBeCloseTo(gainDb, 5);
  });

  it("has no ducking without speech; a zero ramp is one millisecond", () => {
    expect(ambienceGainDb(500, [], mix)).toBe(-18);
    expect(duckAmount(500, [[0, 1000]], 0)).toBe(1);
  });

  it("speaks during each audio segment", () => {
    expect(
      speechIntervals([
        { fileUrl: "/a", offsetMs: 0, durationMs: 1000 },
        { fileUrl: "/b", offsetMs: 1350, durationMs: 800 },
      ]),
    ).toEqual([
      [0, 1000],
      [1350, 2150],
    ]);
  });

  it("is played only when the scene (or its default) keeps a clip that has one", () => {
    const clip = makeClip({
      id: "c",
      scene_id: "s",
      ambience_url: "/assets/clips/c/file?v=1&kind=ambience",
    });
    const kept = makeProject({ ambient_mode: "keep" });
    const scene = makeScene({ id: "s", current_clip: clip, ambient_mode: null });
    expect(sceneAmbience(kept, scene, mix)).toEqual({ fileUrl: clip.ambience_url, mix });
    expect(sceneAmbience(kept, { ...scene, ambient_mode: "drop" }, mix)).toBeNull();
    const dropped = makeProject({ ambient_mode: "drop" });
    expect(sceneAmbience(dropped, { ...scene, ambient_mode: "keep" }, mix)).not.toBeNull();
    expect(sceneAmbience(dropped, scene, mix)).toBeNull();
    const silent = makeScene({
      id: "s",
      current_clip: makeClip({ id: "c", scene_id: "s", ambience_url: null }),
    });
    expect(sceneAmbience(kept, silent, mix)).toBeNull();
    expect(sceneAmbience(kept, scene, null)).toBeNull();
  });

  it("follows the clip's time and the curve's volume in the preview", () => {
    const ambience = { fileUrl: "/amb.m4a", mix };
    // A 4 s clip under a 4.3 s voiceover: the scene is 4.6 s, the clip slowed down 15 %.
    const plan = previewPlan(4000, narration(4300), ambience);
    const video = new FakeMedia();
    const voice = new FakeMedia();
    const sound = Object.assign(new FakeMedia(), { volume: 1 });
    const sync = new PreviewSync(plan, video, [voice], sound);

    sync.play();
    expect(sound.paused).toBe(false);
    expect(sound.playbackRate).toBeCloseTo(1 / plan.slowdown);
    // Under speech from the start: ducked.
    expect(sound.volume).toBeCloseTo(dbToGain(-28));

    sync.seek(4450); // after the voiceover (4.3 s) and its ramp: back to the ambience level
    expect(sound.volume).toBeCloseTo(dbToGain(-18));
    expect(sound.currentTime).toBeCloseTo(4450 / plan.slowdown / 1000);

    sync.pause();
    expect(sound.paused).toBe(true);
  });

  it("needs the ambience element exactly when the plan has an ambience", () => {
    const plan = previewPlan(4000, narration(3000), { fileUrl: "/amb.m4a", mix });
    expect(() => new PreviewSync(plan, new FakeMedia(), [new FakeMedia()])).toThrow();
  });
});
