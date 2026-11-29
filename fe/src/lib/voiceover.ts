import type { ContentStatus, SceneRead, VoiceRead } from "@/lib/api-client";

/** A voice label for pickers and summaries: "Kore (Firm)", or "Kore (Firm) · Female". */
export function voiceLabel(voice: Pick<VoiceRead, "friendly_name" | "gender">): string {
  return voice.gender ? `${voice.friendly_name} · ${voice.gender}` : voice.friendly_name;
}

/**
 * M37: whether the narrator's voice and the only cast member's voice differ in gender (a
 * character has no gender of its own: its voice stands in). False when either is unknown.
 */
export function isNarratorGenderDifferent(
  voices: readonly Pick<VoiceRead, "short_name" | "gender">[],
  narratorVoice: string,
  characterVoice: string | null,
): boolean {
  if (characterVoice === null) {
    return false;
  }
  const genderOf = (name: string) =>
    voices.find((voice) => voice.short_name === name)?.gender?.toLowerCase() ?? null;
  const narrator = genderOf(narratorVoice);
  const character = genderOf(characterVoice);
  return narrator !== null && character !== null && narrator !== character;
}

/** Mirrors the backend: a scene lacks audio when it has none, a draft, or a failed one. */
export function needsAudio(scene: SceneRead): boolean {
  const status = scene.current_audio?.status;
  return status === undefined || status === "draft" || status === "failed";
}

export function isAudioApproved(scene: SceneRead): boolean {
  return scene.current_audio?.status === "approved";
}

export interface PlayAllItem {
  sceneId: string;
  sceneNumber: number;
  fileUrl: string;
  durationMs: number | null;
}

const REVIEWABLE_STATUSES: readonly ContentStatus[] = ["pending_approval", "approved"];

/**
 * What "Play all" plays, in scene order: every current audio with a file that is up for review
 * or approved. Scenes without such audio are skipped (their scene number is kept).
 */
export function playAllQueue(scenes: SceneRead[]): PlayAllItem[] {
  return scenes.flatMap((scene, index) => {
    const audio = scene.current_audio;
    if (!audio?.file_url || !REVIEWABLE_STATUSES.includes(audio.status)) {
      return [];
    }
    return [
      {
        sceneId: scene.id,
        sceneNumber: index + 1,
        fileUrl: audio.file_url,
        durationMs: audio.duration_ms,
      },
    ];
  });
}

export function totalDurationMs(items: { durationMs: number | null }[]): number {
  return items.reduce((total, item) => total + (item.durationMs ?? 0), 0);
}

/** `m:ss`, rounded to whole seconds (e.g. 65 400 ms → "1:05"). */
export function formatDuration(durationMs: number): string {
  const totalSeconds = Math.round(Math.max(0, durationMs) / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}
