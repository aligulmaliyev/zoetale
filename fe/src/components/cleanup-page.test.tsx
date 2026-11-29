import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CleanupList, CleanupVersion } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";

import { CleanupPage } from "./cleanup-page";

function version(id: string, overrides: Partial<CleanupVersion> = {}): CleanupVersion {
  return {
    asset_type: "images",
    asset_id: id,
    version: 1,
    scene_number: 1,
    line_number: null,
    image_kind: "scene",
    character_name: null,
    view: null,
    compilation_title: null,
    bytes: 1_000_000,
    created_at: "2026-11-01T10:00:00Z",
    ...overrides,
  } as CleanupVersion;
}

const LIST: CleanupList = {
  groups: [
    {
      owner_type: "project",
      owner_id: "p-1",
      title: "Volcanoes",
      versions: [version("a-1"), version("a-2", { asset_type: "clips", version: 2 })],
      bytes: 2_000_000,
    },
    {
      owner_type: "series",
      owner_id: "s-1",
      title: "Lamb tales",
      versions: [
        version("a-3", {
          asset_type: "character-designs",
          scene_number: null,
          character_name: "Quzu",
          view: "main",
        }),
      ],
      bytes: 1_000_000,
    },
  ],
  total_bytes: 3_000_000,
} as CleanupList;

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <CleanupPage />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CleanupPage", () => {
  it("deletes the chosen old versions after a confirmation and shows what it freed", async () => {
    let list = LIST;
    const api = mockApi({
      "GET /account/storage": () => ({
        used_bytes: 2_147_483_648,
        limit_bytes: 10_737_418_240,
        reconciled_at: "2026-11-20T09:00:00Z",
        is_stale: false,
      }),
      "GET /account/cleanup": () => list,
      "POST /account/cleanup": () => {
        list = { groups: [LIST.groups[1]!], total_bytes: 1_000_000 } as CleanupList;
        return { deleted_count: 2, skipped_count: 0, freed_bytes: 2_000_000 };
      },
    });
    renderPage();

    expect(await screen.findByText("Scene 1 · image v1")).toBeInTheDocument();
    expect(screen.getByText("Quzu · Main design v1")).toBeInTheDocument();
    const remove = screen.getByRole("button", { name: "Delete selected" });
    expect(remove).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all in “Volcanoes”" }));
    expect(screen.getByText(/Selected: 2/)).toBeInTheDocument();
    fireEvent.click(remove);

    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(api.callsTo("POST", "/account/cleanup")).toHaveLength(1));
    expect(api.callsTo("POST", "/account/cleanup")[0]?.body).toEqual({
      items: [
        { asset_type: "images", asset_id: "a-1" },
        { asset_type: "clips", asset_id: "a-2" },
      ],
    });
    expect(await screen.findByText(/Deleted 2 old versions/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Volcanoes")).not.toBeInTheDocument());
  });

  it("says so when nothing can be cleaned up", async () => {
    mockApi({
      "GET /account/storage": () => ({
        used_bytes: 2_147_483_648,
        limit_bytes: 10_737_418_240,
        reconciled_at: "2026-11-20T09:00:00Z",
        is_stale: false,
      }),
      "GET /account/cleanup": () => ({ groups: [], total_bytes: 0 }),
    });
    renderPage();
    expect(
      await screen.findByText("Nothing to clean up: every old version is still needed."),
    ).toBeInTheDocument();
  });
});
