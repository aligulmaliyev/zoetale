import { describe, expect, it } from "vitest";

import type { MusicTrackRead } from "@/lib/api-client";

import { formatFileSize, isDefaultTrack, pickableTracks, tracksByRole } from "./music";

function track(overrides: Partial<MusicTrackRead>): MusicTrackRead {
  return {
    id: "t",
    series_id: "s",
    project_id: null,
    role: "bed",
    title: "Track",
    source: "upload",
    status: "approved",
    file_url: "/music-tracks/t/file",
    mime_type: "audio/mpeg",
    duration_ms: 30000,
    size_bytes: 1000,
    model: null,
    prompt_snapshot: null,
    rights_confirmed_at: "2026-09-30T10:00:00Z",
    error_message: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
    ...overrides,
  };
}

describe("music library helpers", () => {
  const tracks = [
    track({ id: "a", role: "intro" }),
    track({ id: "b", role: "bed", status: "pending_approval" }),
    track({ id: "c", role: "bed" }),
  ];

  it("groups tracks by role", () => {
    const grouped = tracksByRole(tracks);
    expect(grouped.intro.map((item) => item.id)).toEqual(["a"]);
    expect(grouped.bed.map((item) => item.id)).toEqual(["b", "c"]);
    expect(grouped.outro).toEqual([]);
  });

  it("offers only approved tracks of a role", () => {
    expect(pickableTracks(tracks, "bed").map((item) => item.id)).toEqual(["c"]);
  });

  it("knows the series' defaults", () => {
    expect(isDefaultTrack(tracks[2]!, { music_bed_track_id: "c" })).toBe(true);
    expect(isDefaultTrack(tracks[0]!, { music_bed_track_id: "a" })).toBe(false);
  });

  it("formats file sizes", () => {
    expect(formatFileSize(25 * 1024 * 1024)).toBe("25.0 MB");
    expect(formatFileSize(300)).toBe("1 KB");
  });
});
