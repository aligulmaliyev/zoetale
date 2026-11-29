import { ApiError } from "@/lib/api-client";

/** M36: the inputs "Use this version again" checks (`details.changed` of `inputs_changed`). */
export const REUSE_INPUTS = [
  "image_prompt",
  "characters",
  "reference_image",
  "scene_image",
  "motion_prompt",
  "speech",
  "regions",
  "end_frame",
  "end_state",
  "duration",
  "text",
  "voice",
  "style",
  "pronunciation",
  "background_crowd",
] as const;

export type ReuseInput = (typeof REUSE_INPUTS)[number];

function isReuseInput(value: unknown): value is ReuseInput {
  return typeof value === "string" && (REUSE_INPUTS as readonly string[]).includes(value);
}

/** The inputs that changed since a version was made, when `error` is the reuse refusal;
 * null for any other error. Unknown codes are left out. */
export function changedInputs(error: unknown): ReuseInput[] | null {
  if (!(error instanceof ApiError) || error.code !== "inputs_changed") {
    return null;
  }
  const changed = error.details.changed;
  return Array.isArray(changed) ? changed.filter(isReuseInput) : [];
}

/** M36: whether changing what a scene shows (its characters or recurring subjects) would
 * send a finished image (with its end frame and clip) back to draft, so it asks first. */
export function sendsImageToDraft(scene: { current_image?: { status: string } | null }): boolean {
  const status = scene.current_image?.status;
  return status === "approved" || status === "pending_approval";
}
