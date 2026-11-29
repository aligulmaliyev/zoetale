import type { Messages } from "@/i18n/messages/en";
import type { AccountEventRead, AccountJobRead, JobType, ProjectStage } from "@/lib/api-client";
import { isNetworkProblem } from "@/lib/quota";
import { routes } from "@/lib/routes";

type Stage = Exclude<ProjectStage, "completed">;

/** Where a job's result is seen: a stage of its project, a series tab, or nowhere (an account
 * job, e.g. a voice sample, is only heard where it was asked for). */
type JobPlace = Stage | "characters" | "music" | "export" | null;

const JOB_PLACES: Record<JobType, JobPlace> = {
  generate_script: "script",
  rewrite_scene: "script",
  // A dub is written into the copy, which starts at its Script stage.
  dub_project: "script",
  generate_image: "storyboard",
  review_scene_image: "storyboard",
  review_audio: "voiceover",
  review_clip: "animation",
  generate_audio: "voiceover",
  generate_line_audio: "voiceover",
  generate_motion_prompts: "animation",
  generate_clip: "animation",
  make_camera_clip: "animation",
  trim_clip: "animation",
  import_clip: "animation",
  restore_ambience: "animation",
  generate_ambience: "animation",
  // The boxes are shown and edited on the clip card.
  detect_character_regions: "animation",
  render_video: "render",
  render_short: "render",
  write_publish_kit: "render",
  generate_thumbnail: "render",
  import_music: "music",
  generate_music: "music",
  generate_character_design: "characters",
  import_character_photo: "characters",
  preview_voice: "characters",
  design_voice: "characters",
  draft_character: "characters",
  suggest_voices: "characters",
  describe_character_photos: "characters",
  describe_character_design: "characters",
  export_series_zip: "export",
  render_compilation: "export",
  sample_voice: null,
};

/** Jobs whose `target_id` is the character itself (the others target a version or nothing). */
const CHARACTER_TARGETS: ReadonlySet<JobType> = new Set([
  "preview_voice",
  "design_voice",
  "suggest_voices",
  "describe_character_photos",
  "describe_character_design",
]);

type JobPlacement = Pick<
  AccountJobRead,
  "job_type" | "project_id" | "series_id" | "is_library" | "scene_id" | "target_id"
>;

/** The page that shows a job's work, at its scene when it has one; null when there is none. */
export function jobHref(job: JobPlacement): string | null {
  const place = JOB_PLACES[job.job_type];
  if (place === null) {
    return null;
  }
  if (job.project_id) {
    // A narration project's own music library is on its Render page.
    const stage =
      place === "music" || place === "export" || place === "characters" ? "render" : place;
    const scene = job.scene_id ? `?scene=${job.scene_id}` : "";
    return `${routes.project(job.project_id).page(stage)}${scene}`;
  }
  if (!job.series_id) {
    return null;
  }
  const characterId = CHARACTER_TARGETS.has(job.job_type) ? job.target_id : null;
  if (job.is_library) {
    return characterId ? routes.character(characterId) : routes.characters;
  }
  if (place === "music" || place === "export") {
    return routes.series(job.series_id).tab(place);
  }
  return characterId
    ? routes.series(job.series_id).character(characterId)
    : routes.series(job.series_id).characters;
}

type JobOwner = Pick<
  AccountJobRead,
  "project_title" | "series_title" | "is_library" | "episode_number"
>;

/** What a job (or event) works for: the project or episode, and for an episode its series
 * and number ("Series · E3"). */
export function jobOwner(
  job: JobOwner,
  messages: Messages,
): { title: string; context: string | null } {
  const context =
    job.series_title && job.episode_number
      ? messages.home.episodeOf(job.series_title, job.episode_number)
      : null;
  if (job.project_title) {
    return { title: job.project_title, context };
  }
  if (job.is_library) {
    return { title: messages.accountJobs.library, context: null };
  }
  return { title: job.series_title ?? messages.accountJobs.account, context: null };
}

/** What a waiting job is waiting for: its place in the queue, the provider (a clip that
 * polls between runs), or a retry. */
export function waitingLabel(
  job: Pick<AccountJobRead, "queue_position" | "wait_count">,
  messages: Messages,
): string {
  if (job.queue_position !== null && job.queue_position !== undefined) {
    return messages.accountJobs.queuePosition(job.queue_position);
  }
  return job.wait_count > 0
    ? messages.accountJobs.waitingProvider
    : messages.accountJobs.waitingRetry;
}

/** "< 1 min", "≈ 4 min", "≈ 2 h" for an estimated time left. */
export function formatEta(seconds: number, messages: Messages): string {
  const text = messages.accountJobs;
  if (seconds < 60) {
    return text.etaUnderMinute;
  }
  if (seconds < 3600) {
    return text.etaMinutes(Math.round(seconds / 60));
  }
  return text.etaHours(Math.round(seconds / 3600));
}

/** Checks every image makes by itself, and voice samples: their successes would bury the
 * events the user cares about (their failures are kept). */
const QUIET_WHEN_SUCCEEDED: ReadonlySet<JobType> = new Set([
  "review_scene_image",
  "review_audio",
  "review_clip",
  "detect_character_regions",
  "sample_voice",
]);

export function isNotableEvent(event: Pick<AccountEventRead, "kind" | "job_type">): boolean {
  return !(
    event.kind === "job_succeeded" &&
    event.job_type !== null &&
    event.job_type !== undefined &&
    QUIET_WHEN_SUCCEEDED.has(event.job_type)
  );
}

/** Where an event leads: a job's page as `jobHref`; a voice replacement to the voices it
 * changed (a project's Voiceover page, the series' characters). */
export function eventHref(
  event: Pick<
    AccountEventRead,
    "kind" | "job_type" | "project_id" | "series_id" | "is_library" | "scene_id" | "target_id"
  >,
): string | null {
  if (event.job_type) {
    return jobHref({ ...event, job_type: event.job_type });
  }
  if (event.project_id) {
    return routes.project(event.project_id).voiceover;
  }
  return event.series_id ? routes.series(event.series_id).characters : null;
}

/** M37: network failures this close together mean an unstable connection, not N problems. */
export const UNSTABLE_NETWORK_WINDOW_MS = 60 * 1000;

/**
 * M37: the ids of failed jobs whose network errors came at least two within one minute;
 * the Home page shows one "connection looks unstable" banner instead of their rows. Empty
 * when there is no such cluster.
 */
export function unstableNetworkEventIds(
  events: readonly Pick<AccountEventRead, "id" | "kind" | "error_message" | "occurred_at">[],
  windowMs: number = UNSTABLE_NETWORK_WINDOW_MS,
): Set<string> {
  const failures = events
    .filter((event) => event.kind === "job_failed" && isNetworkProblem(event.error_message))
    .map((event) => ({ id: event.id, at: Date.parse(event.occurred_at) }))
    .sort((left, right) => left.at - right.at);
  const ids = new Set<string>();
  failures.forEach((failure, index) => {
    const neighbours = [failures[index - 1], failures[index + 1]];
    if (neighbours.some((other) => other && Math.abs(other.at - failure.at) <= windowMs)) {
      ids.add(failure.id);
    }
  });
  return ids;
}

/** M36: events of one kind for one piece of work within this long become one row. */
export const EVENT_GROUP_WINDOW_MS = 10 * 60 * 1000;

export type EventGroup<T> = { event: T; count: number };

type GroupableEvent = Pick<
  AccountEventRead,
  "kind" | "job_type" | "project_id" | "series_id" | "occurred_at" | "is_unresolved"
>;

/** M36: newest-first events folded into rows ("9 clips finished · Kamilla"): an event joins
 * the row above it when it has the same kind, job type, project and series, the same
 * resolution, and happened within `windowMs` of that row's newest event. Voice
 * replacements are never folded (each names its own character). */
export function groupEvents<T extends GroupableEvent>(
  events: readonly T[],
  windowMs: number = EVENT_GROUP_WINDOW_MS,
): EventGroup<T>[] {
  const groups: EventGroup<T>[] = [];
  for (const event of events) {
    const last = groups.at(-1);
    if (
      last &&
      event.kind !== "voice_replaced" &&
      last.event.kind === event.kind &&
      last.event.job_type === event.job_type &&
      last.event.project_id === event.project_id &&
      last.event.series_id === event.series_id &&
      Boolean(last.event.is_unresolved) === Boolean(event.is_unresolved) &&
      Date.parse(last.event.occurred_at) - Date.parse(event.occurred_at) <= windowMs
    ) {
      last.count += 1;
    } else {
      groups.push({ event, count: 1 });
    }
  }
  return groups;
}
