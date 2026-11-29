import type { BadgeTone } from "@/components/ui/badge";
import type { JobProvider, JobState, JobStatus, JobType } from "@/lib/api-client";

/** Every job type the API knows, for the Jobs page's filter. */
export const JOB_TYPES = [
  "generate_script",
  "generate_image",
  "generate_audio",
  "render_video",
  "generate_character_design",
  "generate_line_audio",
  "preview_voice",
  "design_voice",
  "draft_character",
  "suggest_voices",
  "generate_motion_prompts",
  "generate_clip",
  "export_series_zip",
  "render_compilation",
  "restore_ambience",
  "import_music",
  "generate_music",
  "rewrite_scene",
  "sample_voice",
  "make_camera_clip",
  "import_clip",
  "render_short",
  "write_publish_kit",
  "generate_thumbnail",
  "dub_project",
  "detect_character_regions",
  "describe_character_photos",
  "import_character_photo",
  "generate_ambience",
  "review_scene_image",
  "review_audio",
  "review_clip",
  "describe_character_design",
  "trim_clip",
] as const satisfies readonly JobType[];

// A job type added to the API without being listed above is a type error here.
const ALL_TYPES_LISTED: Exclude<JobType, (typeof JOB_TYPES)[number]> extends never ? true : false =
  true;
void ALL_TYPES_LISTED;

export const JOB_PROVIDERS = [
  "runpod",
  "gemini",
  "elevenlabs",
  "free",
] as const satisfies readonly JobProvider[];

export const JOB_STATES = ["active", "failed", "all"] as const satisfies readonly JobState[];

export function isJobType(value: string | null): value is JobType {
  return value !== null && (JOB_TYPES as readonly string[]).includes(value);
}

export function isJobProvider(value: string | null): value is JobProvider {
  return value !== null && (JOB_PROVIDERS as readonly string[]).includes(value);
}

export function toJobState(value: string | null): JobState {
  return JOB_STATES.find((state) => state === value) ?? "active";
}

/** Status colours keep one meaning: reel for queued or running, green done, red failed. */
export const JOB_STATUS_TONES: Record<JobStatus, BadgeTone> = {
  queued: "info",
  running: "info",
  succeeded: "success",
  failed: "danger",
};

/** A content status (scenes, images, audio, clips, renders) as a badge tone. */
export function contentStatusTone(status: string | null): BadgeTone {
  switch (status) {
    case "approved":
      return "success";
    case "pending_approval":
      return "warning";
    case "failed":
      return "danger";
    case "generating":
      return "info";
    default:
      return "neutral";
  }
}
