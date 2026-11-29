import type { JobRead, ProjectRead, RenderAssetRead, SceneRead } from "@/lib/api-client";
import { isSceneDialogueApproved, sceneDialogueDurationMs } from "@/lib/dialogue";

/** Mirrors the backend (CLAUDE.md §8): each clip is its audio plus 300 ms, in whole frames. */
const CLIP_PADDING_MS = 300;
const RENDER_FPS = 30;

export function clipDurationMs(audioDurationMs: number): number {
  const frameCount = Math.max(
    1,
    Math.round(((audioDurationMs + CLIP_PADDING_MS) * RENDER_FPS) / 1000),
  );
  return (frameCount * 1000) / RENDER_FPS;
}

function sceneAudioDurationMs(project: ProjectRead, scene: SceneRead): number {
  return project.format === "cartoon"
    ? sceneDialogueDurationMs(scene)
    : (scene.current_audio?.duration_ms ?? 0);
}

/** Expected length of the final video, from the current audio of every scene (episode: its
 * assembled dialogue). */
export function expectedRenderDurationMs(project: ProjectRead): number {
  return project.scenes.reduce(
    (total, scene) => total + clipDurationMs(sceneAudioDurationMs(project, scene)),
    0,
  );
}

export type RenderState = "idle" | "rendering" | "ready" | "approved" | "failed" | "invalidated";

/** What the render page shows for the current render version. */
export function renderState(render: RenderAssetRead | null): RenderState {
  switch (render?.status) {
    case "generating":
      return "rendering";
    case "pending_approval":
      return "ready";
    case "approved":
      return "approved";
    case "failed":
      return "failed";
    case "draft":
      // A draft with a file was rendered and later invalidated by an upstream change.
      return render.file_url !== null ? "invalidated" : "idle";
    default:
      return "idle";
  }
}

export interface RenderBlocker {
  sceneNumber: number;
  item: "script" | "image" | "audio" | "clip";
}

/** Scenes whose script, image, audio, or clip is not approved, so the video can't be rendered. */
export function renderBlockers(project: ProjectRead): RenderBlocker[] {
  return project.scenes.flatMap((scene, index): RenderBlocker[] => {
    const sceneNumber = index + 1;
    const blockers: RenderBlocker[] = [];
    if (scene.script_status !== "approved") {
      blockers.push({ sceneNumber, item: "script" });
    }
    if (scene.current_image?.status !== "approved") {
      blockers.push({ sceneNumber, item: "image" });
    }
    const isAudioApproved =
      project.format === "cartoon"
        ? isSceneDialogueApproved(scene)
        : scene.current_audio?.status === "approved";
    if (!isAudioApproved) {
      blockers.push({ sceneNumber, item: "audio" });
    }
    if (scene.current_clip?.status !== "approved") {
      blockers.push({ sceneNumber, item: "clip" });
    }
    return blockers;
  });
}

/** The active job rendering `render`, if the job list has it. */
export function findRenderJob(jobs: JobRead[], render: RenderAssetRead | null): JobRead | null {
  if (render === null) {
    return null;
  }
  return jobs.find((job) => job.job_type === "render_video" && job.target_id === render.id) ?? null;
}
