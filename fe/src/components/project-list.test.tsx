import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ProjectSummary } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";

import { ProjectList } from "./project-list";

function summary(id: string, title: string, stage: ProjectSummary["stage"]): ProjectSummary {
  return {
    id,
    title,
    topic: `About ${title}`,
    format: "narration",
    series_id: null,
    aspect_ratio: "16:9",
    stage,
    scene_count: 3,
    created_at: "2026-09-28T10:00:00Z",
    updated_at: "2026-09-28T10:00:00Z",
  } as ProjectSummary;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ProjectList", () => {
  it("shows the video-specific empty state", async () => {
    mockApi({ "GET /projects": () => ({ projects: [] }) });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectList />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: "Create your first video" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Start with a topic and turn it into a finished video."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New project" })).toHaveAttribute(
      "href",
      "/app/projects/new",
    );
  });

  it("marks completed projects and links them to their video", async () => {
    mockApi({
      "GET /projects": () => ({
        projects: [summary("p-1", "Volcanoes", "completed"), summary("p-2", "Oceans", "voiceover")],
      }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectList />
      </QueryClientProvider>,
    );

    const completed = (await screen.findByRole("link", { name: "Volcanoes" })).closest("li");
    const inProgress = screen.getByRole("link", { name: "Oceans" }).closest("li");
    if (!completed || !inProgress) {
      throw new Error("Project cards not found");
    }
    expect(within(completed).getByText("Completed")).toBeInTheDocument();
    expect(within(completed).getByText(/Watch video/)).toBeInTheDocument();
    expect(within(completed).getByRole("link", { name: "Volcanoes" })).toHaveAttribute(
      "href",
      "/app/projects/p-1/render",
    );
    expect(within(inProgress).getByText("Voiceover")).toBeInTheDocument();
    expect(within(inProgress).queryByText(/Watch video/)).not.toBeInTheDocument();
    expect(within(inProgress).getByRole("link", { name: "Oceans" })).toHaveAttribute(
      "href",
      "/app/projects/p-2",
    );
  });

  it("marks series episodes", async () => {
    mockApi({
      "GET /projects": () => ({
        projects: [
          { ...summary("p-1", "Robots", "storyboard"), format: "cartoon", series_id: "s-1" },
          summary("p-2", "Oceans", "script"),
        ],
      }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectList />
      </QueryClientProvider>,
    );

    const cartoon = (await screen.findByRole("link", { name: "Robots" })).closest("li");
    const narration = screen.getByRole("link", { name: "Oceans" }).closest("li");
    if (!cartoon || !narration) {
      throw new Error("Project cards not found");
    }
    expect(within(cartoon).getByText("Episode")).toBeInTheDocument();
    expect(within(cartoon).getByText("Storyboard")).toBeInTheDocument();
    expect(within(narration).queryByText("Episode")).not.toBeInTheDocument();
  });

  it("deletes the chosen projects together, showing sizes and what cannot go", async () => {
    const api = mockApi({
      "GET /projects": () => ({
        projects: [summary("p-1", "Volcanoes", "completed"), summary("p-2", "Oceans", "voiceover")],
      }),
      "POST /deletions/preview": () => ({
        items: [
          {
            type: "project",
            id: "p-1",
            name: "Volcanoes",
            bytes: 5_000_000,
            problem: null,
            code: null,
          },
          {
            type: "project",
            id: "p-2",
            name: "Oceans",
            bytes: 2_000_000,
            problem: "It has a job running.",
            code: "jobs_active",
          },
        ],
        total_bytes: 5_000_000,
      }),
      "POST /deletions": () => ({
        deleted: [{ type: "project", id: "p-1" }],
        skipped: [],
        freed_bytes: 5_000_000,
      }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProjectList />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("checkbox", { name: "Select all" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));

    const dialog = await screen.findByRole("alertdialog");
    expect(await within(dialog).findByText("It has a job running.")).toBeInTheDocument();
    expect(within(dialog).getByText("Can't be deleted now")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete 1" }));

    await waitFor(() => expect(api.callsTo("POST", "/deletions")).toHaveLength(1));
    expect(api.callsTo("POST", "/deletions")[0]?.body).toEqual({
      items: [{ type: "project", id: "p-1" }],
    });
  });
});
