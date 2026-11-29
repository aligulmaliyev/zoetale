import type { SceneRead } from "@/lib/api-client";

export interface ScriptGuidance {
  missingContent: number[];
  missingVisuals: number[];
  pendingApproval: number[];
}

/** Finds scene-level gaps for the writing checklist without changing any scene data. */
export function analyzeScript(scenes: SceneRead[], isEpisode: boolean): ScriptGuidance {
  return scenes.reduce<ScriptGuidance>(
    (guidance, scene, index) => {
      const hasContent = isEpisode
        ? scene.lines.some((line) => line.text.trim() !== "")
        : scene.narration.trim() !== "";

      if (!hasContent) {
        guidance.missingContent.push(index);
      }
      if (scene.image_prompt.trim() === "") {
        guidance.missingVisuals.push(index);
      }
      if (scene.script_status !== "approved") {
        guidance.pendingApproval.push(index);
      }
      return guidance;
    },
    { missingContent: [], missingVisuals: [], pendingApproval: [] },
  );
}

/** Spoken pace the script writer plans with: about 2.5 words per second. */
export const WORDS_PER_SECOND = 2.5;

/** Silence the render puts between dialogue lines (`DIALOGUE_*_GAP_MS`). */
const LINE_GAP_MS = 350;
const SPEAKER_CHANGE_GAP_MS = 550;

/** The render pads each scene by this much after its speech (`SCENE_PADDING_MS`). */
const SCENE_PADDING_MS = 300;

/** M36: scenes aim at 4-5 s of speech; a scene over 6 s (with its padding) is flagged: a
 * shorter Wan clip costs and takes far less (one segment is at most 8 s). */
export const ONE_CLIP_MAX_MS = 6000;

function wordCount(text: string): number {
  return text.trim() === "" ? 0 : text.trim().split(/\s+/).length;
}

/** How long a scene's speech will run, estimated from its words (and an episode's gaps). */
export function estimateSceneMs(scene: SceneRead, isEpisode: boolean): number {
  if (!isEpisode) {
    return Math.round((wordCount(scene.narration) / WORDS_PER_SECOND) * 1000);
  }
  const speechMs = scene.lines.reduce(
    (sum, line) => sum + (wordCount(line.text) / WORDS_PER_SECOND) * 1000,
    0,
  );
  const gapsMs = scene.lines.slice(1).reduce((sum, line, index) => {
    const previous = scene.lines[index];
    return (
      sum + (line.character_id === previous.character_id ? LINE_GAP_MS : SPEAKER_CHANGE_GAP_MS)
    );
  }, 0);
  return Math.round(speechMs + gapsMs);
}

export interface DurationGuidance {
  /** Every scene's estimate, in order. */
  sceneMs: number[];
  totalMs: number;
  /** Scenes whose speech needs more than one video segment (a second clip, a second price). */
  longScenes: number[];
}

export function analyzeDuration(scenes: SceneRead[], isEpisode: boolean): DurationGuidance {
  const sceneMs = scenes.map((scene) => estimateSceneMs(scene, isEpisode));
  return {
    sceneMs,
    totalMs: sceneMs.reduce((sum, value) => sum + value, 0),
    longScenes: sceneMs.flatMap((value, index) =>
      value + SCENE_PADDING_MS > ONE_CLIP_MAX_MS ? [index] : [],
    ),
  };
}
