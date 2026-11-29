import type { ContentStatus, ProjectRead, ProjectStage } from "@/lib/api-client";
import { isSceneDialogueApproved } from "@/lib/dialogue";

// The same for narration projects and episodes (characters are prepared per series).
const STAGE_ORDER: readonly ProjectStage[] = [
  "script",
  "storyboard",
  "voiceover",
  "animation",
  "render",
  "completed",
];

export function isStageBefore(stage: ProjectStage, other: ProjectStage): boolean {
  return STAGE_ORDER.indexOf(stage) < STAGE_ORDER.indexOf(other);
}

/** Audio depends only on the approved script, so it can be made while the storyboard is
 * reviewed (mirrors `AUDIO_FROM_STAGE` in the backend); Continue keeps every gate. */
export const AUDIO_FROM_STAGE: ProjectStage = "storyboard";

export function canMakeAudio(stage: ProjectStage): boolean {
  return !isStageBefore(stage, AUDIO_FROM_STAGE);
}

function isApproved(asset: { status: ContentStatus } | null): boolean {
  return asset?.status === "approved";
}

/** Mirrors the backend stage gates (CLAUDE.md §5): may the project leave `stage`? */
export function isStageComplete(project: ProjectRead, stage: ProjectStage): boolean {
  const { scenes } = project;
  const isEpisode = project.format === "cartoon";
  switch (stage) {
    case "script":
      return (
        scenes.length > 0 &&
        scenes.every(
          (scene) => scene.script_status === "approved" && (!isEpisode || scene.lines.length > 0),
        )
      );
    case "storyboard":
      return scenes.length > 0 && scenes.every((scene) => isApproved(scene.current_image));
    case "voiceover":
      return (
        scenes.length > 0 &&
        scenes.every((scene) =>
          isEpisode ? isSceneDialogueApproved(scene) : isApproved(scene.current_audio),
        )
      );
    case "animation":
      return scenes.length > 0 && scenes.every((scene) => isApproved(scene.current_clip));
    case "render":
      return isApproved(project.current_render);
    case "completed":
      return false;
  }
}
