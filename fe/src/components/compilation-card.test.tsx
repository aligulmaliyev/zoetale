import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  CompilationRead,
  CompilationRenderAssetRead,
  ContentStatus,
  ProjectSummary,
} from "@/lib/api-client";
import { numberEpisodes } from "@/lib/export";
import { mockApi } from "@/test/mock-api";

import { CompilationCard } from "./compilation-card";
import { CompilationEditor } from "./compilation-editor";

const SERIES_ID = "series-1";

function episode(id: string, day: number, stage: ProjectSummary["stage"]): ProjectSummary {
  const createdAt = `2026-09-0${day}T00:00:00Z`;
  return {
    id,
    title: `Title ${id}`,
    topic: "",
    format: "cartoon",
    series_id: SERIES_ID,
    stage,
    aspect_ratio: "16:9",
    scene_count: 3,
    thumbnail_url: null,
    review_count: 0,
    created_at: createdAt,
    updated_at: createdAt,
  };
}

const EPISODES = numberEpisodes([
  episode("a", 1, "completed"),
  episode("b", 2, "completed"),
  episode("c", 3, "voiceover"),
  episode("d", 4, "completed"),
]);

function renderAsset(status: ContentStatus): CompilationRenderAssetRead {
  return {
    id: "render-1",
    compilation_id: "comp-1",
    version: 1,
    is_current: true,
    status,
    error_message: null,
    file_url: status === "generating" ? null : "/assets/compilation-renders/render-1/file?v=1",
    duration_ms: 4000,
    render_snapshot: [],
    has_end_card: false,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
  };
}

function compilation(overrides: Partial<CompilationRead> = {}): CompilationRead {
  return {
    id: "comp-1",
    series_id: SERIES_ID,
    title: "Best of",
    has_title_cards: true,
    title_card_seconds: 3,
    episodes: [
      { project_id: "a", title: "Title a", stage: "completed", is_completed: true },
      { project_id: "b", title: "Title b", stage: "completed", is_completed: true },
    ],
    is_ready_to_render: true,
    current_render: null,
    created_at: "2026-09-30T10:00:00Z",
    updated_at: "2026-09-30T10:00:00Z",
    ...overrides,
  };
}

function renderCard(item: CompilationRead) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(["series", SERIES_ID, "compilations"], [item]);
  return render(
    <QueryClientProvider client={queryClient}>
      <CompilationCard compilation={item} episodes={EPISODES} aspectRatio="16:9" renderJob={null} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CompilationEditor", () => {
  it("offers only completed episodes, reorders them, and submits the order", () => {
    const onSubmit = vi.fn();
    render(
      <CompilationEditor
        episodes={EPISODES}
        initial={{ title: "", project_ids: ["a"], has_title_cards: true, title_card_seconds: 3 }}
        submitLabel="Create"
        isSubmitting={false}
        onSubmit={onSubmit}
      />,
    );

    const addList = screen.getByRole("list", { name: "Add episodes" });
    expect(within(addList).queryByText(/Title c/)).toBeNull();
    fireEvent.click(within(addList).getByLabelText(/Episode 4 · Title d/));
    fireEvent.click(screen.getByRole("button", { name: "Move Title d up" }));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: " Season 1 " } });
    fireEvent.click(screen.getByLabelText("Title cards"));
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(onSubmit).toHaveBeenCalledWith({
      title: "Season 1",
      project_ids: ["d", "a"],
      has_title_cards: false,
      title_card_seconds: 3,
    });
  });

  it("cannot be saved without an episode", () => {
    render(
      <CompilationEditor
        episodes={EPISODES}
        initial={{ title: "X", project_ids: ["a"], has_title_cards: true, title_card_seconds: 3 }}
        submitLabel="Create"
        isSubmitting={false}
        onSubmit={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Remove Title a" }));

    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });
});

describe("CompilationCard", () => {
  it("renders a compilation", async () => {
    const api = mockApi({
      "POST /compilations/comp-1/render": () => ({ id: "job-1", job_type: "render_compilation" }),
      [`GET /series/${SERIES_ID}/compilations`]: () => ({
        compilations: [compilation({ current_render: renderAsset("generating") })],
      }),
    });
    renderCard(compilation());

    fireEvent.click(screen.getByRole("button", { name: "Render compilation" }));

    await waitFor(() => expect(api.callsTo("POST", "/compilations/comp-1/render")).toHaveLength(1));
  });

  it("approves a render waiting for review", async () => {
    const approved = compilation({ current_render: renderAsset("approved") });
    const api = mockApi({ "POST /compilations/comp-1/render/approve": () => approved });
    renderCard(compilation({ current_render: renderAsset("pending_approval") }));

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() =>
      expect(api.callsTo("POST", "/compilations/comp-1/render/approve")).toHaveLength(1),
    );
  });

  it("cannot render while an episode is no longer completed", () => {
    mockApi({});
    renderCard(
      compilation({
        is_ready_to_render: false,
        episodes: [{ project_id: "a", title: "Title a", stage: "render", is_completed: false }],
      }),
    );

    expect(screen.getByRole("button", { name: "Render compilation" })).toBeDisabled();
    expect(screen.getByText(/no longer completed/)).toBeInTheDocument();
  });

  it("sends only what changed and shows that the video went back to draft", async () => {
    const api = mockApi({
      "PATCH /compilations/comp-1": () => ({
        compilation: compilation({
          episodes: [...compilation().episodes].reverse(),
          current_render: renderAsset("draft"),
        }),
        invalidations: [
          {
            item_type: "compilation_render",
            item_id: "render-1",
            reason: "compilation_edited",
            project_id: null,
            details: null,
          },
        ],
      }),
    });
    renderCard(compilation({ current_render: renderAsset("approved") }));

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Move Title b up" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/compilations/comp-1")).toHaveLength(1));
    expect(api.calls[0]?.body).toEqual({ project_ids: ["b", "a"] });
    expect(await screen.findByText(/Compilation video: its episodes/)).toBeInTheDocument();
  });
});
