import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ContentStatus,
  JobRead,
  ProjectRead,
  RenderAssetRead,
  SceneRead,
} from "@/lib/api-client";
import {
  makeAudio,
  makeClip,
  makeImage,
  makeProject,
  makeScene,
  PROJECT_ID,
} from "@/test/fixtures";
import { deferred, mockApi } from "@/test/mock-api";

import { RenderStage } from "./render-stage";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;
const API_BASE_URL = "http://api.test/api/v1";
const VOICES = [
  {
    short_name: "Kore",
    locale: "en-US",
    gender: "Female",
    friendly_name: "Aria",
    description: "",
  },
];

let serverProject: ProjectRead;
let activeJobs: JobRead[];
let canBurnSubtitles: boolean;

function scene(index: number, overrides: Partial<SceneRead> = {}): SceneRead {
  const id = `scene-${index + 1}`;
  return makeScene({
    id,
    position: index,
    script_status: "approved",
    current_image: makeImage({ id: `image-${index + 1}`, scene_id: id, status: "approved" }),
    current_audio: makeAudio({
      id: `audio-${index + 1}`,
      scene_id: id,
      status: "approved",
      duration_ms: 4700, // + 300 ms padding = 5 s per clip
    }),
    current_clip: makeClip({ id: `clip-${index + 1}`, scene_id: id, status: "approved" }),
    ...overrides,
  });
}

function makeRender(status: ContentStatus, version = 1): RenderAssetRead {
  const id = `render-v${version}`;
  const hasFile = status !== "generating" && status !== "failed";
  return {
    id,
    project_id: PROJECT_ID,
    version,
    is_current: true,
    status,
    error_message: status === "failed" ? "ffmpeg exited with code 1" : null,
    file_url: hasFile ? `/assets/renders/${id}/file?v=${version}` : null,
    duration_ms: hasFile ? 10000 : null,
    created_at: "2026-09-28T10:00:00Z",
    updated_at: "2026-09-28T10:00:00Z",
  } as RenderAssetRead;
}

function renderJob(overrides: Partial<JobRead> = {}): JobRead {
  return {
    id: "job-render",
    job_type: "render_video",
    status: "running",
    project_id: PROJECT_ID,
    series_id: null,
    target_id: serverProject.current_render?.id ?? "render-v1",
    attempts: 1,
    payload: {},
    result: null,
    error_message: null,
    started_at: "2026-09-28T10:00:00Z",
    finished_at: null,
    run_after: "2026-09-28T10:00:00Z",
    progress_percent: null,
    created_at: "2026-09-28T10:00:00Z",
    updated_at: "2026-09-28T10:00:00Z",
    ...overrides,
  };
}

function project(stage: ProjectRead["stage"], render: RenderAssetRead | null) {
  serverProject = makeProject({
    title: "Volcanoes",
    stage,
    scenes: [scene(0), scene(1)],
    current_render: render,
  });
}

/** Backend-like routes for the render page. */
function routes(overrides: Record<string, (call: { body: unknown }) => unknown> = {}) {
  return {
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: activeJobs }),
    "GET /projects": () => ({ projects: [] }),
    "GET /voices?provider=gemini&language=en-US": () => ({ provider: "gemini", voices: VOICES }),
    "GET /health": () => ({
      status: "ok",
      is_ffmpeg_available: true,
      can_burn_subtitles: canBurnSubtitles,
    }),
    [`POST ${PROJECT_PATH}/render`]: () => {
      const previous = serverProject.current_render;
      const render = makeRender("generating", (previous?.version ?? 0) + 1);
      serverProject = { ...serverProject, stage: "render", current_render: render };
      const job = renderJob({ status: "queued", target_id: render.id, attempts: 0 });
      activeJobs = [job];
      return job;
    },
    [`POST ${PROJECT_PATH}/render/approve`]: () => {
      serverProject = {
        ...serverProject,
        stage: "completed",
        current_render: serverProject.current_render && {
          ...serverProject.current_render,
          status: "approved",
        },
      };
      return serverProject;
    },
    ...overrides,
  };
}

function renderStage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RenderStage projectId={PROJECT_ID} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  project("render", null);
  activeJobs = [];
  canBurnSubtitles = true;
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("RenderStage", () => {
  describe("idle", () => {
    it("summarises the video and starts a render with subtitles", async () => {
      const api = mockApi(routes());
      renderStage();

      expect(await screen.findByText("2 scenes")).toBeInTheDocument();
      expect(screen.getByText("0:10")).toBeInTheDocument();
      expect(screen.getByText("16:9 · landscape (1280×720)")).toBeInTheDocument();
      expect(await screen.findByText("Aria · Female")).toBeInTheDocument();

      const subtitles = screen.getByRole("checkbox", { name: "Burn in subtitles" });
      await waitFor(() => expect(subtitles).toBeEnabled());
      fireEvent.click(subtitles);
      fireEvent.click(screen.getByRole("button", { name: "Render video" }));

      await waitFor(() =>
        expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toEqual([
          expect.objectContaining({ body: { burn_subtitles: true, caption_style: "plain" } }),
        ]),
      );
      expect(await screen.findByText("Rendering the video…")).toBeInTheDocument();
    });

    it("shows subtitles as unavailable when the server's ffmpeg lacks the filter", async () => {
      canBurnSubtitles = false;
      const api = mockApi(routes());
      renderStage();

      expect(
        await screen.findByText(/built without the subtitles filter/, { exact: false }),
      ).toBeInTheDocument();
      const subtitles = screen.getByRole("checkbox", { name: "Burn in subtitles" });
      expect(subtitles).toBeDisabled();
      expect(subtitles).not.toBeChecked();

      fireEvent.click(screen.getByRole("button", { name: "Render video" }));
      await waitFor(() =>
        expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toEqual([
          expect.objectContaining({ body: { burn_subtitles: false, caption_style: "plain" } }),
        ]),
      );
    });

    it("can't render before the project reaches the render stage", async () => {
      project("animation", null);
      mockApi(routes());
      renderStage();

      expect(
        await screen.findByText(/continue from the Animation stage to render/),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Render video" })).toBeDisabled();
    });
  });

  describe("rendering", () => {
    it("shows the job's progress", async () => {
      project("render", makeRender("generating"));
      activeJobs = [renderJob({ progress_percent: 42 })];
      mockApi(routes());
      renderStage();

      const bar = await screen.findByRole("progressbar", { name: "Render progress" });
      await waitFor(() => expect(bar).toHaveAttribute("aria-valuenow", "42"));
      expect(screen.getByText("42%")).toBeInTheDocument();
      expect(screen.getByRole("checkbox", { name: "Burn in subtitles" })).toBeDisabled();
      expect(screen.queryByRole("button", { name: "Render video" })).not.toBeInTheDocument();
    });

    it("is indeterminate until the job reports progress", async () => {
      project("render", makeRender("generating"));
      activeJobs = [renderJob({ status: "queued", progress_percent: null })];
      mockApi(routes());
      renderStage();

      const bar = await screen.findByRole("progressbar", { name: "Render progress" });
      expect(bar).not.toHaveAttribute("aria-valuenow");
      expect(bar).toHaveAttribute("aria-valuetext", "Waiting to start…");
    });

    it("shows the video once the job finishes", async () => {
      project("render", makeRender("generating"));
      activeJobs = [renderJob({ progress_percent: 90 })];
      mockApi(routes());
      renderStage();

      await screen.findByText("90%");
      activeJobs = [];
      serverProject = { ...serverProject, current_render: makeRender("pending_approval") };

      expect(
        await screen.findByRole("heading", { name: "Your video is ready" }, { timeout: 4000 }),
      ).toBeInTheDocument();
    });
  });

  describe("done", () => {
    it("plays the video and downloads it as an attachment", async () => {
      project("render", makeRender("pending_approval", 3));
      mockApi(routes());
      renderStage();

      const video = await screen.findByLabelText("Final video: Volcanoes");
      expect(video).toHaveAttribute("src", `${API_BASE_URL}/assets/renders/render-v3/file?v=3`);
      expect(video).toHaveAttribute("controls");
      const download = screen.getByRole("link", { name: "Download the video “Volcanoes”" });
      expect(download).toHaveAttribute(
        "href",
        `${API_BASE_URL}/assets/renders/render-v3/file?v=3&download=true`,
      );
      expect(screen.getByText("Version 3")).toBeInTheDocument();
    });

    it("approves optimistically and completes the project", async () => {
      project("render", makeRender("pending_approval"));
      const response = deferred<ProjectRead>();
      const api = mockApi(
        routes({
          [`POST ${PROJECT_PATH}/render/approve`]: () => response.promise,
        }),
      );
      renderStage();

      fireEvent.click(await screen.findByRole("button", { name: "Approve video" }));

      // Optimistic: the approve button is gone before the server answers.
      await waitFor(() =>
        expect(screen.queryByRole("button", { name: "Approve video" })).not.toBeInTheDocument(),
      );
      expect(api.callsTo("POST", `${PROJECT_PATH}/render/approve`)).toHaveLength(1);
      serverProject = {
        ...serverProject,
        stage: "completed",
        current_render: makeRender("approved"),
      };
      response.resolve(serverProject);

      expect(await screen.findByText("Project completed")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Back to projects" })).toHaveAttribute(
        "href",
        "/app/projects",
      );
    });

    it("rolls back the approval when the server rejects it", async () => {
      project("render", makeRender("pending_approval"));
      mockApi(
        routes({
          [`POST ${PROJECT_PATH}/render/approve`]: () =>
            new Response(
              JSON.stringify({
                error: { code: "invalid_transition", message: "Render is stale.", details: {} },
              }),
              { status: 409 },
            ),
        }),
      );
      renderStage();

      fireEvent.click(await screen.findByRole("button", { name: "Approve video" }));

      expect(await screen.findByText("Render is stale.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Approve video" })).toBeEnabled();
      expect(screen.queryByText("Project completed")).not.toBeInTheDocument();
    });

    it("asks before re-rendering an approved video", async () => {
      project("completed", makeRender("approved"));
      const api = mockApi(routes());
      renderStage();

      fireEvent.click(await screen.findByRole("button", { name: "Re-render" }));
      const dialog = await screen.findByRole("alertdialog", { name: "Render the video again?" });
      expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toHaveLength(0);
      fireEvent.click(within(dialog).getByRole("button", { name: "Render again" }));

      await waitFor(() => expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toHaveLength(1));
      expect(await screen.findByText("Rendering the video…")).toBeInTheDocument();
    });
  });

  describe("failed", () => {
    it("shows the error and retries", async () => {
      project("render", makeRender("failed"));
      const api = mockApi(routes());
      renderStage();

      expect(await screen.findByText("Rendering failed")).toBeInTheDocument();
      expect(screen.getByText("ffmpeg exited with code 1")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Try again" }));

      await waitFor(() => expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toHaveLength(1));
      expect(await screen.findByText("Rendering the video…")).toBeInTheDocument();
    });
  });

  describe("invalidated", () => {
    it("explains a scene change and offers to re-render", async () => {
      project("render", makeRender("draft"));
      const api = mockApi(routes());
      renderStage();

      expect(await screen.findByText("The video is out of date")).toBeInTheDocument();
      expect(screen.getByText(/added, removed, or reordered/)).toBeInTheDocument();
      expect(screen.queryByLabelText("Final video: Volcanoes")).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Re-render" }));

      await waitFor(() => expect(api.callsTo("POST", `${PROJECT_PATH}/render`)).toHaveLength(1));
    });

    it("lists what needs approval again and links to that stage", async () => {
      project("voiceover", makeRender("draft"));
      serverProject = {
        ...serverProject,
        scenes: [
          scene(0),
          scene(1, {
            current_audio: makeAudio({ id: "audio-2", scene_id: "scene-2", status: "draft" }),
          }),
        ],
      };
      mockApi(routes());
      renderStage();

      expect(await screen.findByText("The video is out of date")).toBeInTheDocument();
      expect(screen.getByText("Scene 2: audio")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Go to Voiceover" })).toHaveAttribute(
        "href",
        `/app${PROJECT_PATH}/voiceover`,
      );
      expect(screen.queryByRole("button", { name: "Re-render" })).not.toBeInTheDocument();
    });
  });
});
