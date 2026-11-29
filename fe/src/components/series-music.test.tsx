import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MusicLibraryRead, MusicTrackRead } from "@/lib/api-client";
import { makeSeries, SERIES_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { SeriesMusic } from "./series-music";

function track(overrides: Partial<MusicTrackRead>): MusicTrackRead {
  return {
    id: "bed-1",
    series_id: SERIES_ID,
    project_id: null,
    role: "bed",
    title: "Calm bed",
    source: "generated",
    status: "approved",
    file_url: "/music-tracks/bed-1/file",
    mime_type: "audio/mpeg",
    duration_ms: 30000,
    size_bytes: 480000,
    model: "lyria-3-clip-preview",
    prompt_snapshot: "calm",
    rights_confirmed_at: null,
    error_message: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
    ...overrides,
  };
}

function library(tracks: MusicTrackRead[], price = 0.04): MusicLibraryRead {
  return {
    tracks,
    generation: {
      is_available: true,
      unavailable_reason: null,
      model: "lyria-3-clip-preview",
      price_usd: price,
    },
    max_upload_bytes: 25 * 1024 * 1024,
    intro_max_seconds: 15,
  };
}

function routes(tracks: MusicTrackRead[]) {
  return {
    [`GET /series/${SERIES_ID}`]: () => makeSeries(),
    [`GET /series/${SERIES_ID}/music`]: () => library(tracks),
    [`GET /series/${SERIES_ID}/jobs?status=active`]: () => ({ jobs: [] }),
  };
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <SeriesMusic seriesId={SERIES_ID} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SeriesMusic", () => {
  it("makes an approved track the series' bed", async () => {
    const api = mockApi({
      ...routes([track({}), track({ id: "bed-2", status: "pending_approval", title: "New" })]),
      [`PATCH /series/${SERIES_ID}`]: () => ({
        ...makeSeries({ music_bed_track_id: "bed-1" }),
        invalidations: [
          {
            item_type: "render",
            item_id: "r",
            reason: "music_changed",
            project_id: "episode-1",
            details: null,
          },
        ],
      }),
    });
    renderPage();

    const bed = await screen.findByLabelText("Background bed");
    // Only approved tracks can be picked.
    expect(screen.queryByRole("option", { name: "New" })).not.toBeInTheDocument();
    fireEvent.change(bed, { target: { value: "bed-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save music" }));

    await waitFor(() => expect(api.callsTo("PATCH", `/series/${SERIES_ID}`)).toHaveLength(1));
    expect(api.callsTo("PATCH", `/series/${SERIES_ID}`)[0]?.body).toEqual({
      music_bed_track_id: "bed-1",
    });
    expect(await screen.findByText(/the music it plays changed/)).toBeInTheDocument();
  });

  it("uploads only after the rights are confirmed", async () => {
    const api = mockApi({
      ...routes([]),
      [`POST /series/${SERIES_ID}/music/upload`]: () => ({
        id: "job-1",
        job_type: "import_music",
        status: "queued",
        series_id: SERIES_ID,
        project_id: null,
        target_id: "t",
      }),
    });
    renderPage();

    const file = new File(["ID3"], "theme.mp3", { type: "audio/mpeg" });
    fireEvent.change(await screen.findByLabelText("File"), { target: { files: [file] } });
    const upload = screen.getByRole("button", { name: "Upload" });
    expect(upload).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/I hold the rights/));
    fireEvent.click(upload);

    await waitFor(() =>
      expect(api.callsTo("POST", `/series/${SERIES_ID}/music/upload`)).toHaveLength(1),
    );
  });

  it("generates at the price it shows", async () => {
    const api = mockApi({
      ...routes([]),
      [`POST /series/${SERIES_ID}/music/generate`]: () => ({
        id: "job-2",
        job_type: "generate_music",
        status: "queued",
        series_id: SERIES_ID,
        project_id: null,
        target_id: "t",
      }),
    });
    renderPage();

    const generate = await screen.findByRole("button", { name: "Generate (10 credits)" });
    const titles = screen.getAllByLabelText("Title");
    fireEvent.change(titles[1]!, { target: { value: "Theme" } });
    fireEvent.change(screen.getByLabelText("What it sounds like"), {
      target: { value: "cheerful ukulele" },
    });
    fireEvent.click(generate);

    await waitFor(() =>
      expect(api.callsTo("POST", `/series/${SERIES_ID}/music/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `/series/${SERIES_ID}/music/generate`)[0]?.body).toEqual({
      role: "bed",
      title: "Theme",
      prompt: "cheerful ukulele",
      expected_cost_usd: 0.04,
    });
  });

  it("shows a failed track's reason", async () => {
    mockApi(
      routes([
        track({
          status: "failed",
          error_message: "The file has no playable audio.",
          file_url: null,
        }),
      ]),
    );
    renderPage();

    expect(await screen.findByText("The file has no playable audio.")).toBeInTheDocument();
  });
});
