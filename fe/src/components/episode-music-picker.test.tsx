import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { EpisodeMusicRead } from "@/lib/api-client";
import { makeProject, PROJECT_ID, SERIES_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { EpisodeMusicPicker } from "./episode-music-picker";

const MUSIC: EpisodeMusicRead = {
  music_mode: "series",
  music_intro_track_id: null,
  music_bed_track_id: null,
  music_outro_track_id: null,
  playing_intro_track_id: null,
  playing_bed_track_id: "bed-1",
  playing_outro_track_id: null,
};

function libraryTrack(id: string, title: string) {
  return {
    id,
    series_id: SERIES_ID,
    role: "bed",
    title,
    source: "upload",
    status: "approved",
    file_url: `/music-tracks/${id}/file`,
    mime_type: "audio/mpeg",
    duration_ms: 30000,
    size_bytes: 1000,
    model: null,
    prompt_snapshot: null,
    rights_confirmed_at: "2026-09-30T10:00:00Z",
    error_message: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("EpisodeMusicPicker", () => {
  it("shows what plays and saves the episode's own picks", async () => {
    const episode = makeProject({ format: "cartoon", series_id: SERIES_ID, music: MUSIC });
    const api = mockApi({
      [`GET /series/${SERIES_ID}/music`]: () => ({
        tracks: [libraryTrack("bed-1", "Series bed"), libraryTrack("bed-2", "Rainy bed")],
        generation: { is_available: true, unavailable_reason: null, model: "m", price_usd: 0 },
        max_upload_bytes: 1000,
        intro_max_seconds: 15,
      }),
      [`PATCH /projects/${PROJECT_ID}`]: () => ({ ...episode, invalidations: [] }),
      [`GET /projects/${PROJECT_ID}`]: () => episode,
    });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <EpisodeMusicPicker project={episode} music={MUSIC} isDisabled={false} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Background bed: Series bed")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Its own picks"));
    fireEvent.change(screen.getByLabelText("Background bed"), { target: { value: "bed-2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save music" }));

    await waitFor(() => expect(api.callsTo("PATCH", `/projects/${PROJECT_ID}`)).toHaveLength(1));
    expect(api.callsTo("PATCH", `/projects/${PROJECT_ID}`)[0]?.body).toEqual({
      music_mode: "custom",
      music_bed_track_id: "bed-2",
    });
  });
});
