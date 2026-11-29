import type {
  ClipEstimateRead,
  ClipSource,
  ClipSourceOptionRead,
  ProjectRead,
  SceneClipEstimateRead,
  SceneRead,
  VideoClipAssetRead,
  VideoPricingRead,
  VideoResolution,
} from "@/lib/api-client";

export const VIDEO_RESOLUTIONS: readonly VideoResolution[] = ["720p", "1080p"];

/** Why the user cannot make AI clips: their role, or this server; null when they can (or
 * while the pricing loads; the server checks again). */
export type EngineBlocker = "not_allowed" | "not_configured";

export function engineBlocker(pricing: VideoPricingRead | undefined): EngineBlocker | null {
  if (pricing === undefined) {
    return null;
  }
  const info = pricing.ai;
  if (info.unavailable_reason !== null) {
    return info.is_allowed ? "not_configured" : "not_allowed";
  }
  return info.is_allowed ? null : "not_allowed";
}

export const CLIP_SOURCES: readonly ClipSource[] = ["ai", "lip_sync", "camera"];

/** Problems that make a clip source unusable for the scene. The scene's own blockers (no
 * audio, too long) apply to every source and are shown with the generate button. */
const SOURCE_PROBLEMS = [
  "engine_not_allowed",
  "engine_not_configured",
  "no_character_shown",
  "too_many_characters",
  "no_speaker_shown",
  "regions_missing",
  "audio_not_approved",
  // M33: an AI clip with the end frame on waits for the end frame's approval.
  "end_frame_missing",
  // M43: an admin switched the feature off (lip-sync) for this account.
  "feature_disabled",
] as const;

export type SourceProblem = (typeof SOURCE_PROBLEMS)[number];

/** What a source would make of the scene: its cost and why it cannot be chosen. */
export function sourceOption(
  estimate: SceneClipEstimateRead | null,
  source: ClipSource,
): ClipSourceOptionRead | null {
  return estimate?.sources.find((item) => item.source === source) ?? null;
}

export function sourceProblem(option: ClipSourceOptionRead | null): SourceProblem | null {
  const problem = option?.problem;
  return SOURCE_PROBLEMS.find((item) => item === problem) ?? null;
}

/** A source with this problem can still be chosen: lip-sync without the characters' boxes
 * (M26) finds them when chosen, and its clip waits for them; an AI clip waits for its end
 * frame's approval (M33). */
export function isChoosableProblem(problem: SourceProblem): boolean {
  return problem === "regions_missing" || problem === "end_frame_missing";
}

/** A lip-sync clip: its length is the speech it follows, so it always plays at 1.0×. */
export function isAudioDrivenClip(clip: VideoClipAssetRead | null): boolean {
  return clip?.provider === "runpod_talking_head";
}

const HAND_WORDS = /\b(hand|hands|arm|arms|finger|fingers|fist|fists)\b/i;

/** M36-0: the check found a stray hand in a lip-sync clip (something vanishing or wrong
 * anatomy, about a hand or an arm). The talking head fills an empty lower foreground with
 * a hand: an image framed closer (chest-up) avoids it. */
export function needsCloserFraming(clip: VideoClipAssetRead | null): boolean {
  return (
    isAudioDrivenClip(clip) &&
    (clip?.review?.issues ?? []).some(
      (issue) =>
        (issue.code === "object_vanishes" || issue.code === "anatomy") &&
        HAND_WORDS.test(issue.detail),
    )
  );
}

/** "8 s + 6 s", with ", slowed 3 %" when the render slows the clip down to fit. */
export function planLabel(segmentSeconds: readonly number[], slowdown: number): string {
  const segments = segmentSeconds.map((seconds) => `${seconds} s`).join(" + ");
  const percent = Math.round((slowdown - 1) * 100);
  return percent > 0 ? `${segments}, slowed ${percent} %` : segments;
}

export function sceneEstimate(
  estimate: ClipEstimateRead | undefined,
  sceneId: string,
): SceneClipEstimateRead | null {
  return estimate?.scenes.find((item) => item.scene_id === sceneId) ?? null;
}

/** Why a scene cannot be animated yet, or null when a clip can be generated. */
export type ClipBlocker =
  | "image"
  | "audio"
  | "motion_prompt"
  | "too_long"
  | "generating"
  | "source"
  | "regions"
  | "end_frame";

export function clipBlocker(
  scene: SceneRead,
  estimate: SceneClipEstimateRead | null,
): ClipBlocker | null {
  if (scene.current_image?.status !== "approved") {
    return "image";
  }
  if (scene.current_clip?.status === "generating") {
    return "generating";
  }
  // The chosen source cannot be used (the role, this server, or a lip-sync rule), or
  // lip-sync waits for the characters' boxes.
  const problem = sourceProblem(sourceOption(estimate, scene.clip_source));
  if (problem === "regions_missing") {
    return "regions";
  }
  if (problem === "end_frame_missing") {
    return "end_frame";
  }
  if (problem !== null) {
    return "source";
  }
  if (estimate?.problem === "scene_too_long") {
    return "too_long";
  }
  if (estimate?.problem === "no_audio") {
    return "audio";
  }
  if (scene.clip_source !== "camera" && !scene.motion_prompt.trim()) {
    return "motion_prompt";
  }
  return null;
}

// Words that ask for speech or sound; the backend keeps its own prompts free of them.
const SPEECH_PATTERN =
  /\b(speak\w*|says|saying|said|talk\w*|tell(?:s|ing)?|chim\w* in|deliver\w* (?:his|her|their|a|the) lines?|conversation|dialogue|whisper\w*|sing(?:s|ing)?|shout\w*|call\w* out|listen\w*|hear(?:s|ing)?|chuckl\w*)\b/gi;

/**
 * The words of a motion prompt that describe speech (lower case, each once). An AI clip is not
 * lip-synced: they make lips move out of time with the voices.
 */
export function speechWords(motionPrompt: string): string[] {
  const found = motionPrompt.match(SPEECH_PATTERN) ?? [];
  return [...new Set(found.map((word) => word.toLowerCase()))];
}

/** "Generate all clips" can run: something lacks a clip and every such scene can have one. */
export function canGenerateAllClips(
  scenes: readonly SceneRead[],
  missing: ClipEstimateRead | undefined,
): boolean {
  if (!missing || missing.scenes.length === 0) {
    return false;
  }
  return missing.scenes.every((item) => {
    const scene = scenes.find((candidate) => candidate.id === item.scene_id);
    return scene !== undefined && clipBlocker(scene, item) === null;
  });
}

/** What is said in a scene: its narration, or the dialogue as "Name: text" lines. */
export function sceneSpeech(project: ProjectRead, scene: SceneRead, narrator: string): string {
  if (project.format !== "cartoon") {
    return scene.narration;
  }
  return scene.lines
    .map((line) => {
      const speaker = project.cast.find((character) => character.id === line.character_id);
      return `${speaker?.name ?? narrator}: ${line.text}`;
    })
    .join("\n");
}

/** A spending limit typed by the user, in whole credits (M42): "" is no limit; otherwise a
 * non-negative whole number (spaces, commas, and dots between thousands allowed). */
export function parseSpendingLimit(value: string): number | null | "invalid" {
  const trimmed = value.trim().replace(/[\s,.](?=\d{3}(\D|$))/g, "");
  if (trimmed === "") {
    return null;
  }
  if (!/^\d+$/.test(trimmed)) {
    return "invalid";
  }
  return Number(trimmed);
}

/** M36: a planned clip over this long is offered "Split into two shots". */
export const SPLIT_OFFER_MS = 6000;

/**
 * M36: where "Split into two shots" splits the scene (null: it cannot be split): an
 * episode at its middle line (needs two lines or more; the line index), a narration at the
 * sentence end nearest the middle (a character offset), or the word boundary nearest the
 * middle when it has one sentence.
 */
export function clipSplitPoint(scene: SceneRead, isEpisode: boolean): number | null {
  if (isEpisode) {
    return scene.lines.length >= 2 ? Math.floor(scene.lines.length / 2) : null;
  }
  const text = scene.narration;
  const middle = text.length / 2;
  const nearest = (offsets: number[]) =>
    offsets.reduce<number | null>(
      (best, offset) =>
        best === null || Math.abs(offset - middle) < Math.abs(best - middle) ? offset : best,
      null,
    );
  // After a sentence's punctuation and its spaces, with text left on both sides.
  const inside = (offset: number) =>
    text.slice(0, offset).trim() !== "" && text.slice(offset).trim() !== "";
  const sentenceEnds = [...text.matchAll(/[.!?…]+["»”)]*\s+/g)]
    .map((match) => (match.index ?? 0) + match[0].length)
    .filter(inside);
  if (sentenceEnds.length > 0) {
    return nearest(sentenceEnds);
  }
  const wordStarts = [...text.matchAll(/\s+/g)]
    .map((match) => (match.index ?? 0) + match[0].length)
    .filter(inside);
  return nearest(wordStarts);
}
