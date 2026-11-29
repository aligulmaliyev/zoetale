import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ProjectSummary } from "@/lib/api-client";
import { SERIES_ID, makeCharacter, makeSeries } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { EpisodeList } from "./episode-list";

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderList() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EpisodeList seriesId={SERIES_ID} />
    </QueryClientProvider>,
  );
}

describe("EpisodeList", () => {
  it("offers New episode without a ready character (the narrator can speak)", async () => {
    const draft = makeCharacter({ id: "a", name: "Ada" }, { main: "pending_approval" });
    mockApi({
      [`GET /series/${SERIES_ID}`]: () => makeSeries({ characters: [draft] }),
      [`GET /series/${SERIES_ID}/episodes`]: () => ({ projects: [] }),
    });
    renderList();

    expect(await screen.findByRole("link", { name: /New episode/ })).toHaveAttribute(
      "href",
      `/app/series/${SERIES_ID}/episodes/new`,
    );
    expect(screen.getByText("Set up your series")).toBeInTheDocument();
  });

  it("links to the new-episode page once a character is ready", async () => {
    mockApi({
      [`GET /series/${SERIES_ID}`]: () =>
        makeSeries({ characters: [makeCharacter({ id: "a", name: "Ada" })] }),
      [`GET /series/${SERIES_ID}/episodes`]: () => ({ projects: [] }),
    });
    renderList();

    expect(await screen.findByRole("link", { name: /New episode/ })).toHaveAttribute(
      "href",
      `/app/series/${SERIES_ID}/episodes/new`,
    );
  });

  it("deletes the chosen episodes together, showing sizes and what cannot go", async () => {
    const episode = (id: string, title: string) =>
      ({
        id,
        title,
        topic: `About ${title}`,
        format: "cartoon",
        series_id: SERIES_ID,
        aspect_ratio: "16:9",
        stage: "script",
        scene_count: 3,
        review_count: 0,
        thumbnail_url: null,
        created_at: "2026-09-28T10:00:00Z",
        updated_at: "2026-09-28T10:00:00Z",
      }) as unknown as ProjectSummary;
    const api = mockApi({
      [`GET /series/${SERIES_ID}`]: () =>
        makeSeries({ characters: [makeCharacter({ id: "a", name: "Ada" })] }),
      [`GET /series/${SERIES_ID}/episodes`]: () => ({
        projects: [episode("e-1", "The lamb"), episode("e-2", "The wolf")],
      }),
      "POST /deletions/preview": () => ({
        items: [
          {
            type: "project",
            id: "e-1",
            name: "The lamb",
            bytes: 4_000_000,
            problem: null,
            code: null,
          },
          {
            type: "project",
            id: "e-2",
            name: "The wolf",
            bytes: 1_000_000,
            problem: "It is in a compilation being rendered.",
            code: "invalid_transition",
          },
        ],
        total_bytes: 4_000_000,
      }),
      "POST /deletions": () => ({
        deleted: [{ type: "project", id: "e-1" }],
        skipped: [],
        freed_bytes: 4_000_000,
      }),
    });
    renderList();

    fireEvent.click(await screen.findByRole("checkbox", { name: "Select “The lamb”" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select “The wolf”" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(
      await within(dialog).findByText("It is in a compilation being rendered."),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete 1" }));

    await waitFor(() => expect(api.callsTo("POST", "/deletions")).toHaveLength(1));
    expect(api.callsTo("POST", "/deletions")[0]?.body).toEqual({
      items: [{ type: "project", id: "e-1" }],
    });
  });
});
