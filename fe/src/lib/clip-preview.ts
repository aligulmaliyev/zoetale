import type { AudioMixRead, ProjectRead, SceneRead, VideoClipAssetRead } from "@/lib/api-client";
import { gapAfterLineMs, isSceneDialogueApproved } from "@/lib/dialogue";
import { clipDurationMs } from "@/lib/render";

/**
 * "Preview with voiceover": the approved clip and the scene's approved audio played together
 * in the browser, timed as the render will cut them (CLAUDE.md §8 "Stage 5"):
 * - the scene lasts its audio plus 300 ms, in whole frames (`clipDurationMs`);
 * - a clip shorter than the scene is slowed down to fill it exactly (`playbackRate` < 1);
 *   a longer one plays at normal speed and is cut at the scene's end;
 * - the video is muted; the clip's generated sound (its ambience) plays only when the scene
 *   keeps it, at the render's level and ducked in the speech intervals on the same curve
 *   (`ambienceGainDb` mirrors `app/media/ambience.py`);
 * - an episode's lines follow each other with the render's gaps.
 */

/** One audio file placed on the scene's timeline. */
export interface AudioSegment {
  fileUrl: string;
  offsetMs: number;
  durationMs: number;
}

/** How the ambience is mixed (from `GET /audio-mix`). */
export interface AmbienceMix {
  levelDb: number;
  duckDb: number;
  rampMs: number;
}

/** The clip's ambience, when the scene keeps it: timed like the clip (slowed or cut). */
export interface PreviewAmbience {
  fileUrl: string;
  mix: AmbienceMix;
}

/** When someone speaks, on the scene's timeline: [startMs, endMs]. */
export type SpeechInterval = readonly [number, number];

export interface PreviewPlan {
  /** The scene's length in the render: the audio plus padding, whole frames. */
  sceneMs: number;
  clipMs: number;
  /** How much the render slows the clip down (1: not at all; a longer clip is cut). */
  slowdown: number;
  audio: AudioSegment[];
  ambience: PreviewAmbience | null;
  speechIntervals: SpeechInterval[];
}

const MIN_RAMP_MS = 1;

export function ambienceMix(read: AudioMixRead): AmbienceMix {
  return {
    levelDb: read.ambient_level_db,
    duckDb: read.ambient_duck_db,
    rampMs: read.ambient_duck_ramp_ms,
  };
}

/** The scene speaks during each audio segment (the voiceover, or each line). */
export function speechIntervals(audio: readonly AudioSegment[]): SpeechInterval[] {
  return audio
    .filter((segment) => segment.durationMs > 0)
    .map((segment) => [segment.offsetMs, segment.offsetMs + segment.durationMs] as const);
}

/** How far the ambience is ducked at a time (0 to 1), with linear ramps of `rampMs`
 * before each interval and after it. Mirrors `duck_amount` in `app/media/ambience.py`. */
export function duckAmount(
  timeMs: number,
  intervals: readonly SpeechInterval[],
  rampMs: number,
): number {
  const ramp = Math.max(rampMs, MIN_RAMP_MS);
  let amount = 0;
  for (const [startMs, endMs] of intervals) {
    const rising = (timeMs - (startMs - ramp)) / ramp;
    const falling = (endMs + ramp - timeMs) / ramp;
    amount = Math.max(amount, Math.min(Math.max(Math.min(rising, falling), 0), 1));
  }
  return amount;
}

/** The ambience's gain (dB) at a time of the scene: the render's curve. */
export function ambienceGainDb(
  timeMs: number,
  intervals: readonly SpeechInterval[],
  mix: AmbienceMix,
): number {
  return mix.levelDb + mix.duckDb * duckAmount(timeMs, intervals, mix.rampMs);
}

export function dbToGain(db: number): number {
  return 10 ** (db / 20);
}

/** The ambience the render plays under a scene: the current clip's, when the scene (or
 * its default) keeps it; null otherwise. */
export function sceneAmbience(
  project: ProjectRead,
  scene: SceneRead,
  mix: AmbienceMix | null,
): PreviewAmbience | null {
  const fileUrl = scene.current_clip?.ambience_url;
  const mode = scene.ambient_mode ?? project.ambient_mode;
  return fileUrl && mix !== null && mode === "keep" ? { fileUrl, mix } : null;
}

/** Audio drifting further than this from the timeline is moved back into place. */
export const DRIFT_TOLERANCE_MS = 120;

/** The clip's own length: measured, or planned when not measured yet. */
export function clipLengthMs(clip: VideoClipAssetRead): number {
  return (
    clip.duration_ms ?? clip.segment_seconds.reduce((total, seconds) => total + seconds, 0) * 1000
  );
}

/**
 * The approved audio of a scene on its timeline: the narration from 0, or every line with the
 * render's gaps. Null while any of it is not approved (or has no file or duration).
 */
export function sceneAudioSegments(project: ProjectRead, scene: SceneRead): AudioSegment[] | null {
  if (project.format !== "cartoon") {
    const audio = scene.current_audio;
    if (audio?.status !== "approved" || !audio.file_url || !audio.duration_ms) {
      return null;
    }
    return [{ fileUrl: audio.file_url, offsetMs: 0, durationMs: audio.duration_ms }];
  }
  if (!isSceneDialogueApproved(scene)) {
    return null;
  }
  const segments: AudioSegment[] = [];
  let offsetMs = 0;
  for (const [index, line] of scene.lines.entries()) {
    const audio = line.current_audio;
    if (!audio?.file_url || !audio.duration_ms) {
      return null;
    }
    segments.push({ fileUrl: audio.file_url, offsetMs, durationMs: audio.duration_ms });
    offsetMs += audio.duration_ms + gapAfterLineMs(scene.lines, index);
  }
  return segments;
}

/** The scene's audio length: where its last segment ends. */
export function audioLengthMs(segments: readonly AudioSegment[]): number {
  return segments.reduce((end, segment) => Math.max(end, segment.offsetMs + segment.durationMs), 0);
}

/** How the render fits the clip (and its ambience) to the scene. A lip-sync clip
 * (`isSpeedFixed`) follows the speech, so the render never slows it down. */
export function previewPlan(
  clipMs: number,
  audio: AudioSegment[],
  ambience: PreviewAmbience | null = null,
  isSpeedFixed = false,
): PreviewPlan {
  if (clipMs <= 0) {
    throw new Error("A clip has a positive length.");
  }
  const sceneMs = clipDurationMs(audioLengthMs(audio));
  return {
    sceneMs,
    clipMs,
    slowdown: isSpeedFixed ? 1 : Math.max(1, sceneMs / clipMs),
    audio,
    ambience,
    speechIntervals: speechIntervals(audio),
  };
}

/** The clip's own time (ms) at a scene time: slowed down, so it advances more slowly. */
export function clipTimeMs(plan: PreviewPlan, sceneTimeMs: number): number {
  return clamp(sceneTimeMs, 0, plan.sceneMs) / plan.slowdown;
}

/** The index of the audio segment that sounds at a scene time, or null (a gap, or after). */
export function activeSegmentIndex(plan: PreviewPlan, sceneTimeMs: number): number | null {
  const index = plan.audio.findIndex(
    (segment) =>
      sceneTimeMs >= segment.offsetMs && sceneTimeMs < segment.offsetMs + segment.durationMs,
  );
  return index === -1 ? null : index;
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), high);
}

/** What the sync needs of a media element (an HTMLMediaElement, or a fake in tests). */
export interface MediaLike {
  currentTime: number;
  playbackRate: number;
  readonly paused: boolean;
  play(): Promise<void> | void;
  pause(): void;
}

/** Start an element without an unhandled rejection: a `play()` cut short by our own
 * `pause()` (switching segments, stopping) rejects with an AbortError, and a play the browser
 * blocks leaves the element paused, so the next tick tries again. Neither is an error here. */
function startPlaying(element: MediaLike): void {
  const started = element.play();
  if (started) {
    started.catch(() => undefined);
  }
}

/** The ambience element: its volume follows the gain curve. */
export interface AmbienceMediaLike extends MediaLike {
  volume: number;
}

/** Only one preview plays at a time on a page. */
const nowPlaying: { sync: PreviewSync | null } = { sync: null };

/**
 * Keeps a muted clip and its audio segments on one timeline. The clip is the clock: the
 * scene time is its current time times the slowdown. `tick` (called every animation frame
 * while playing) corrects audio drift, switches segments, and stops at the scene's end.
 */
export class PreviewSync {
  private playing = false;
  private ended = false;

  constructor(
    readonly plan: PreviewPlan,
    private readonly video: MediaLike,
    private readonly audio: readonly MediaLike[],
    private readonly ambience: AmbienceMediaLike | null = null,
  ) {
    if (audio.length !== plan.audio.length) {
      throw new Error("Every audio segment needs its media element.");
    }
    if ((ambience === null) !== (plan.ambience === null)) {
      throw new Error("The ambience needs its media element.");
    }
    video.playbackRate = 1 / plan.slowdown;
    if (ambience) {
      ambience.playbackRate = 1 / plan.slowdown;
    }
  }

  get isPlaying(): boolean {
    return this.playing;
  }

  get isEnded(): boolean {
    return this.ended;
  }

  /** The scene time (ms), from the clip's position. */
  get positionMs(): number {
    return clamp(this.video.currentTime * 1000 * this.plan.slowdown, 0, this.plan.sceneMs);
  }

  play(): void {
    if (nowPlaying.sync !== null && nowPlaying.sync !== this) {
      nowPlaying.sync.pause();
    }
    nowPlaying.sync = this;
    if (this.ended || this.positionMs >= this.plan.sceneMs) {
      this.seek(0);
    }
    this.ended = false;
    this.playing = true;
    this.video.playbackRate = 1 / this.plan.slowdown;
    startPlaying(this.video);
    this.syncAudio(this.positionMs, { isForced: true });
  }

  pause(): void {
    this.playing = false;
    if (nowPlaying.sync === this) {
      nowPlaying.sync = null;
    }
    this.video.pause();
    for (const element of this.audio) {
      element.pause();
    }
    this.ambience?.pause();
  }

  /** Move both to a scene time; playback continues if it was playing. */
  seek(sceneTimeMs: number): void {
    const position = clamp(sceneTimeMs, 0, this.plan.sceneMs);
    this.ended = false;
    this.video.currentTime = clipTimeMs(this.plan, position) / 1000;
    this.syncAudio(position, { isForced: true });
  }

  /** The ambience's gain (linear) at a scene time; 0 without ambience. */
  ambienceGain(sceneTimeMs: number): number {
    const ambience = this.plan.ambience;
    return ambience
      ? dbToGain(ambienceGainDb(sceneTimeMs, this.plan.speechIntervals, ambience.mix))
      : 0;
  }

  /** Called every frame while playing (and when the clip reports its time). */
  tick(): void {
    if (!this.playing) {
      return;
    }
    const position = this.positionMs;
    if (position >= this.plan.sceneMs) {
      this.finish();
      return;
    }
    this.syncAudio(position, { isForced: false });
  }

  /** The clip ended on its own (a clip no longer than the scene): the scene ends too. */
  handleClipEnded(): void {
    if (this.playing) {
      this.finish();
    }
  }

  private finish(): void {
    this.pause();
    this.ended = true;
    this.video.currentTime = clipTimeMs(this.plan, this.plan.sceneMs) / 1000;
  }

  private syncAudio(position: number, { isForced }: { isForced: boolean }): void {
    this.syncAmbience(position, isForced);
    const active = activeSegmentIndex(this.plan, position);
    this.audio.forEach((element, index) => {
      if (index !== active) {
        if (!element.paused) {
          element.pause();
        }
        return;
      }
      const expectedSeconds = (position - this.plan.audio[index].offsetMs) / 1000;
      const driftMs = Math.abs(element.currentTime - expectedSeconds) * 1000;
      if (isForced || driftMs > DRIFT_TOLERANCE_MS) {
        element.currentTime = expectedSeconds;
      }
      if (this.playing && element.paused) {
        startPlaying(element);
      } else if (!this.playing && !element.paused) {
        element.pause();
      }
    });
  }

  /** The ambience runs on the clip's own time (slowed like it), at the curve's volume. */
  private syncAmbience(position: number, isForced: boolean): void {
    const element = this.ambience;
    if (!element) {
      return;
    }
    element.volume = Math.min(1, this.ambienceGain(position));
    element.playbackRate = 1 / this.plan.slowdown;
    const expectedSeconds = clipTimeMs(this.plan, position) / 1000;
    const driftMs = Math.abs(element.currentTime - expectedSeconds) * 1000;
    if (isForced || driftMs > DRIFT_TOLERANCE_MS) {
      element.currentTime = expectedSeconds;
    }
    if (this.playing && element.paused) {
      startPlaying(element);
    } else if (!this.playing && !element.paused) {
      element.pause();
    }
  }
}
