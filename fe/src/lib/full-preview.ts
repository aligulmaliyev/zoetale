import type { ProjectRead } from "@/lib/api-client";
import {
  clipLengthMs,
  previewPlan,
  sceneAmbience,
  sceneAudioSegments,
  type AmbienceMix,
  type PreviewPlan,
} from "@/lib/clip-preview";

/** One scene of the whole-video preview: its clip, timed with its approved audio. */
export interface PreviewShot {
  sceneId: string;
  /** 1-based, as the scene is numbered on every page. */
  sceneNumber: number;
  clipUrl: string;
  plan: PreviewPlan;
  /** What is said in the scene (narration, or an episode's lines). */
  caption: string;
}

export interface PreviewSequence {
  shots: PreviewShot[];
  /** Scene numbers left out: no finished clip or no approved audio yet. */
  skipped: number[];
}

/** The scenes the render would join, in order, each planned as the render cuts it. */
export function previewSequence(project: ProjectRead, mix: AmbienceMix | null): PreviewSequence {
  const shots: PreviewShot[] = [];
  const skipped: number[] = [];
  project.scenes.forEach((scene, index) => {
    const clip = scene.current_clip;
    const segments = sceneAudioSegments(project, scene);
    const isClipReady =
      clip !== null &&
      clip.file_url !== null &&
      clip.status !== "generating" &&
      clip.status !== "failed";
    if (!isClipReady || segments === null || segments.length === 0 || clipLengthMs(clip) <= 0) {
      skipped.push(index + 1);
      return;
    }
    shots.push({
      sceneId: scene.id,
      sceneNumber: index + 1,
      clipUrl: clip.file_url as string,
      plan: previewPlan(clipLengthMs(clip), segments, sceneAmbience(project, scene, mix)),
      caption: scene.narration || scene.lines.map((line) => line.text).join(" "),
    });
  });
  return { shots, skipped };
}

/** Where each shot starts on the whole video's timeline (ms). */
export function shotOffsets(shots: readonly PreviewShot[]): number[] {
  const offsets: number[] = [];
  let at = 0;
  for (const shot of shots) {
    offsets.push(at);
    at += shot.plan.sceneMs;
  }
  return offsets;
}

export function sequenceLengthMs(shots: readonly PreviewShot[]): number {
  return shots.reduce((sum, shot) => sum + shot.plan.sceneMs, 0);
}
