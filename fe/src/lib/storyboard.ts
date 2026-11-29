import type { ImageAssetRead, SceneRead } from "@/lib/api-client";

/**
 * Where the two-step "Generate images" flow is (CLAUDE.md §8): scene 1 is generated and
 * approved first, then it is the character reference for every other scene.
 */
export type ReferenceFlowState =
  | { kind: "no_scenes" }
  | { kind: "needs_reference" }
  | { kind: "reference_generating" }
  | { kind: "reference_pending" }
  | { kind: "ready_for_rest"; remainingCount: number }
  | { kind: "all_queued" };

/** Mirrors the backend: a scene lacks an image when it has none, a draft, or a failed one. */
function needsImage(scene: SceneRead): boolean {
  const status = scene.current_image?.status;
  return status === undefined || status === "draft" || status === "failed";
}

export function referenceFlowState(scenes: SceneRead[]): ReferenceFlowState {
  if (scenes.length === 0) {
    return { kind: "no_scenes" };
  }
  const [firstScene, ...otherScenes] = scenes;
  switch (firstScene.current_image?.status) {
    case "approved": {
      const remainingCount = otherScenes.filter(needsImage).length;
      return remainingCount > 0
        ? { kind: "ready_for_rest", remainingCount }
        : { kind: "all_queued" };
    }
    case "generating":
      return { kind: "reference_generating" };
    case "pending_approval":
      return { kind: "reference_pending" };
    default:
      return { kind: "needs_reference" };
  }
}

/** Skipping the reference queues every scene lacking an image at once; offered before step 2. */
export function canSkipReference(scenes: SceneRead[]): boolean {
  const { kind } = referenceFlowState(scenes);
  const isBeforeStepTwo =
    kind === "needs_reference" || kind === "reference_generating" || kind === "reference_pending";
  return isBeforeStepTwo && scenes.slice(1).some(needsImage);
}

/** Only an older version that finished generating can become current again (it has a file). */
export function canRestoreVersion(image: ImageAssetRead): boolean {
  return !image.is_current && image.file_url !== null && image.status === "draft";
}

/** The version was generated from another scene prompt than the one saved now. */
export function wasMadeFromOtherPrompt(image: ImageAssetRead, imagePrompt: string): boolean {
  return image.prompt_snapshot !== null && !image.prompt_snapshot.includes(imagePrompt.trim());
}

/** M33: quality mode with two candidates draws every new image twice. */
export function hasTwoCandidates(project: {
  quality_mode: string;
  image_candidates: number;
}): boolean {
  return project.quality_mode === "on" && project.image_candidates === 2;
}
