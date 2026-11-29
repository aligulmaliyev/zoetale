import type { MusicMode, MusicOwner, MusicRole, MusicTrackRead } from "@/lib/api-client";

export const MUSIC_ROLES: readonly MusicRole[] = ["intro", "bed", "outro"];
export const MUSIC_MODES: readonly MusicMode[] = ["series", "off", "custom"];

/** The field of a series (or an episode) that names its track of a role. */
export const TRACK_FIELDS = {
  intro: "music_intro_track_id",
  bed: "music_bed_track_id",
  outro: "music_outro_track_id",
} as const satisfies Record<MusicRole, string>;

export type TrackField = (typeof TRACK_FIELDS)[MusicRole];

/** Tracks grouped by role, each group oldest first (as the server lists them). */
export function tracksByRole(
  tracks: readonly MusicTrackRead[],
): Record<MusicRole, MusicTrackRead[]> {
  const grouped: Record<MusicRole, MusicTrackRead[]> = { intro: [], bed: [], outro: [] };
  for (const track of tracks) {
    grouped[track.role].push(track);
  }
  return grouped;
}

/** The approved tracks of a role: the only ones a series or an episode can pick. */
export function pickableTracks(
  tracks: readonly MusicTrackRead[],
  role: MusicRole,
): MusicTrackRead[] {
  return tracks.filter((track) => track.role === role && track.status === "approved");
}

/** Whether a track is picked by the series (as a default). */
export function isDefaultTrack(
  track: MusicTrackRead,
  defaults: Partial<Record<TrackField, string | null>>,
): boolean {
  return defaults[TRACK_FIELDS[track.role]] === track.id;
}

/** The file size as "3.2 MB" / "640 KB". */
export function formatFileSize(bytes: number): string {
  return bytes >= 1024 * 1024
    ? `${(bytes / (1024 * 1024)).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** The library a track belongs to. */
export function ownerOf(track: MusicTrackRead): MusicOwner {
  return track.series_id
    ? { kind: "series", id: track.series_id }
    : { kind: "project", id: track.project_id ?? "" };
}

/** A narration project chooses no music or its own picks (it has no series). */
export const NARRATION_MUSIC_MODES: readonly MusicMode[] = ["off", "custom"];
