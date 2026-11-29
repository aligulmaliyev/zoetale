import type { CharacterRead, ContentStatus, DialogueLineRead, SceneRead } from "@/lib/api-client";

/** Mirrors `DIALOGUE_LINE_GAP_MS` and `DIALOGUE_SPEAKER_CHANGE_GAP_MS` (backend defaults). */
export const SAME_SPEAKER_GAP_MS = 350;
export const SPEAKER_CHANGE_GAP_MS = 550;
/** Mirrors the render: every scene clip is its audio plus 300 ms of padding. */
export const SCENE_PADDING_MS = 300;
/** Mirrors the backend: a scene has at most 8 dialogue lines. */
export const MAX_LINES_PER_SCENE = 8;

/** Silence after a line in the assembled scene audio: none after the last line. */
export function gapAfterLineMs(lines: DialogueLineRead[], index: number): number {
  if (index >= lines.length - 1) {
    return 0;
  }
  return lines[index].character_id === lines[index + 1].character_id
    ? SAME_SPEAKER_GAP_MS
    : SPEAKER_CHANGE_GAP_MS;
}

/** Mirrors the backend: a line lacks audio when it has none, a draft, or a failed one. */
export function needsLineAudio(line: DialogueLineRead): boolean {
  const status = line.current_audio?.status;
  return status === undefined || status === "draft" || status === "failed";
}

export function allLines(scenes: SceneRead[]): DialogueLineRead[] {
  return scenes.flatMap((scene) => scene.lines);
}

export function isLineAudioApproved(line: DialogueLineRead): boolean {
  return line.current_audio?.status === "approved";
}

/** Every line of the scene has approved audio (and it has lines). */
export function isSceneDialogueApproved(scene: SceneRead): boolean {
  return scene.lines.length > 0 && scene.lines.every(isLineAudioApproved);
}

/** Length of a scene's assembled dialogue: every line's audio plus the gaps between them. */
export function sceneDialogueDurationMs(scene: SceneRead): number {
  return scene.lines.reduce(
    (total, line, index) =>
      total + (line.current_audio?.duration_ms ?? 0) + gapAfterLineMs(scene.lines, index),
    0,
  );
}

export interface DialoguePlayItem {
  lineId: string;
  sceneId: string;
  sceneNumber: number;
  characterId: string | null;
  fileUrl: string;
  durationMs: number | null;
  /** Silence before the next item: the line gap, or the clip padding at a scene's end. */
  gapAfterMs: number;
}

const REVIEWABLE_STATUSES: readonly ContentStatus[] = ["pending_approval", "approved"];

/**
 * What "Play all" plays: every line audio with a file that is up for review or approved, in
 * scene and line order, each followed by the silence the render puts after it. A line without
 * such audio is skipped (its gap is kept, so the timing still sounds like the video).
 */
export function dialoguePlayQueue(scenes: SceneRead[]): DialoguePlayItem[] {
  const items: DialoguePlayItem[] = [];
  scenes.forEach((scene, sceneIndex) => {
    scene.lines.forEach((line, lineIndex) => {
      const audio = line.current_audio;
      if (!audio?.file_url || !REVIEWABLE_STATUSES.includes(audio.status)) {
        return;
      }
      const isLastLine = lineIndex === scene.lines.length - 1;
      items.push({
        lineId: line.id,
        sceneId: scene.id,
        sceneNumber: sceneIndex + 1,
        characterId: line.character_id,
        fileUrl: audio.file_url,
        durationMs: audio.duration_ms,
        gapAfterMs: isLastLine ? SCENE_PADDING_MS : gapAfterLineMs(scene.lines, lineIndex),
      });
    });
  });
  if (items.length > 0) {
    items[items.length - 1] = { ...items[items.length - 1], gapAfterMs: 0 };
  }
  return items;
}

export function playQueueDurationMs(items: DialoguePlayItem[]): number {
  return items.reduce((total, item) => total + (item.durationMs ?? 0) + item.gapAfterMs, 0);
}

/** The speaker's name: a cast member, or null for the narrator. */
export function speakerOf(
  line: Pick<DialogueLineRead, "character_id">,
  cast: CharacterRead[],
): CharacterRead | null {
  return cast.find((character) => character.id === line.character_id) ?? null;
}
