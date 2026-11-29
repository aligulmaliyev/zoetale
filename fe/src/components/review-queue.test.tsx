import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/test/mock-api";

import { ReviewQueue } from "./review-queue";

afterEach(() => {
  vi.unstubAllGlobals();
});

const summary = {
  topic: "",
  aspect_ratio: "16:9",
  scene_count: 6,
  thumbnail_url: null,
  created_at: "2026-10-03T10:00:00Z",
  updated_at: "2026-10-03T10:00:00Z",
};

function renderQueue() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReviewQueue />
    </QueryClientProvider>,
  );
}

describe("ReviewQueue", () => {
  it("links each waiting project and episode to the stage that waits", async () => {
    mockApi({
      "GET /review-queue": () => ({
        projects: [
          {
            ...summary,
            id: "p1",
            title: "Sea",
            format: "narration",
            series_id: null,
            stage: "storyboard",
            review_count: 3,
          },
          {
            ...summary,
            id: "e1",
            title: "Episode",
            format: "cartoon",
            series_id: "s1",
            stage: "voiceover",
            review_count: 1,
          },
        ],
      }),
      "GET /series": () => ({ series: [{ id: "s1", title: "Harbor Friends" }] }),
    });
    renderQueue();

    expect(await screen.findByRole("link", { name: "Review “Sea”" })).toHaveAttribute(
      "href",
      "/app/projects/p1/storyboard",
    );
    expect(screen.getByRole("link", { name: "Review “Episode”" })).toHaveAttribute(
      "href",
      "/app/projects/e1/voiceover",
    );
    expect(screen.getByText("3 to review")).toBeInTheDocument();
    expect(await screen.findByText("Harbor Friends")).toBeInTheDocument();
  });

  it("stays hidden when nothing waits", async () => {
    mockApi({
      "GET /review-queue": () => ({ projects: [] }),
      "GET /series": () => ({ series: [] }),
    });
    renderQueue();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByRole("heading", { name: "Waiting for you" })).not.toBeInTheDocument();
  });
});
