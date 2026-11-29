import type { ContentStatus, ProjectRead, SceneRead } from "@/lib/api-client";
import { clipLengthMs } from "@/lib/clip-preview";
import { gapAfterLineMs } from "@/lib/dialogue";
import { clipDurationMs } from "@/lib/render";

/** A scene with neither audio nor a clip yet still takes room on the timeline. */
export const FALLBACK_SCENE_MS = 4000;

/** The voice lane of the narrator (narration projects, and episode lines without a character). */
export const NARRATOR_LANE = "narrator";

export interface TimelineVoice {
  /** `NARRATOR_LANE` or the speaking character's id. */
  lane: string;
  /** From the scene's start. */
  offsetMs: number;
  durationMs: number;
  isApproved: boolean;
  /** The audio's subtitles (cues from its own start); null when it has none. */
  subtitleUrl: string | null;
}

export interface TimelineScene {
  sceneId: string;
  startMs: number;
  durationMs: number;
  clipStatus: ContentStatus | null;
  /** A finished clip that was invalidated (draft with a file): stale. */
  isClipStale: boolean;
  voices: TimelineVoice[];
  /** The render plays the clip's sound under this scene. */
  hasAmbience: boolean;
}

export interface Timeline {
  totalMs: number;
  scenes: TimelineScene[];
  /** Voice lanes in the order their first line is heard; the narrator first when it speaks. */
  voiceLanes: string[];
}

/** Every voice of a scene on its own timeline: the narration from 0, or each line with the
 * render's gaps. Lines without measured audio are left out (they move nothing). */
function sceneVoices(project: ProjectRead, scene: SceneRead): TimelineVoice[] {
  if (project.format !== "cartoon") {
    const audio = scene.current_audio;
    return audio?.duration_ms
      ? [
          {
            lane: NARRATOR_LANE,
            offsetMs: 0,
            durationMs: audio.duration_ms,
            isApproved: audio.status === "approved",
            subtitleUrl: audio.subtitle_url,
          },
        ]
      : [];
  }
  const voices: TimelineVoice[] = [];
  let offsetMs = 0;
  for (const [index, line] of scene.lines.entries()) {
    const durationMs = line.current_audio?.duration_ms;
    if (!durationMs) {
      continue;
    }
    voices.push({
      lane: line.character_id ?? NARRATOR_LANE,
      offsetMs,
      durationMs,
      isApproved: line.current_audio?.status === "approved",
      subtitleUrl: line.current_audio?.subtitle_url ?? null,
    });
    offsetMs += durationMs + gapAfterLineMs(scene.lines, index);
  }
  return voices;
}

/**
 * The project laid out as the render cuts it (read-only): each scene lasts its speech plus
 * the render's padding in whole frames; without speech, the planned length (`neededMs`), then
 * its clip's, then `FALLBACK_SCENE_MS`.
 */
export function projectTimeline(
  project: ProjectRead,
  neededMs: (sceneId: string) => number | null = () => null,
): Timeline {
  let startMs = 0;
  const lanes = new Set<string>();
  const scenes = project.scenes.map((scene): TimelineScene => {
    const voices = sceneVoices(project, scene);
    const speechEnd = voices.reduce(
      (end, voice) => Math.max(end, voice.offsetMs + voice.durationMs),
      0,
    );
    const clip = scene.current_clip;
    const durationMs =
      speechEnd > 0
        ? clipDurationMs(speechEnd)
        : (neededMs(scene.id) ?? (clip ? clipLengthMs(clip) : 0)) || FALLBACK_SCENE_MS;
    for (const voice of voices) {
      lanes.add(voice.lane);
    }
    const item: TimelineScene = {
      sceneId: scene.id,
      startMs,
      durationMs,
      clipStatus: clip?.status ?? null,
      isClipStale: clip?.status === "draft" && clip.file_url !== null,
      voices,
      hasAmbience:
        Boolean(clip?.ambience_url) && (scene.ambient_mode ?? project.ambient_mode) === "keep",
    };
    startMs += durationMs;
    return item;
  });
  const voiceLanes = [...lanes].sort((a, b) =>
    a === NARRATOR_LANE ? -1 : b === NARRATOR_LANE ? 1 : 0,
  );
  return { totalMs: startMs, scenes, voiceLanes };
}

const TICK_STEPS_S = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600];

/** Ruler marks (ms from 0): the smallest round step that gives at most `maxTicks` marks. */
export function rulerTicks(totalMs: number, maxTicks = 8): number[] {
  if (totalMs <= 0) {
    return [0];
  }
  const stepS =
    TICK_STEPS_S.find((step) => totalMs / (step * 1000) <= maxTicks) ??
    TICK_STEPS_S[TICK_STEPS_S.length - 1];
  const ticks: number[] = [];
  for (let ms = 0; ms <= totalMs; ms += stepS * 1000) {
    ticks.push(ms);
  }
  return ticks;
}

/** "00:07" / "12:40": a timeline position. */
export function formatTimecode(ms: number): string {
  const totalSeconds = Math.floor(Math.max(0, ms) / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}
