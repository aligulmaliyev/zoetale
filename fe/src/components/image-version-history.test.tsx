import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ImageAssetRead, SceneChangeRead, SceneRead } from "@/lib/api-client";
import { makeImage, makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { deferred, mockApi } from "@/test/mock-api";

import { ImageVersionHistory } from "./image-version-history";

const SCENE_ID = "scene-1";
const PROJECT_PATH = `/projects/${PROJECT_ID}`;

const v3Current = makeImage({ id: "image-3", scene_id: SCENE_ID, version: 3, status: "approved" });
const v2Failed = makeImage({
  id: "image-2",
  scene_id: SCENE_ID,
  version: 2,
  is_current: false,
  status: "failed",
  file_url: null,
});
const v1Draft = makeImage({
  id: "image-1",
  scene_id: SCENE_ID,
  version: 1,
  is_current: false,
  status: "draft",
  prompt_snapshot: "Scene: An older prompt",
});

let versions: ImageAssetRead[];

function sceneWith(image: ImageAssetRead): SceneRead {
  return makeScene({
    id: SCENE_ID,
    image_prompt: "An image prompt.",
    script_status: "approved",
    current_image: image,
  });
}

function renderHistory(onRestored = vi.fn(), isDisabled = false) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const scene = sceneWith(v3Current);
  queryClient.setQueryData(["projects", PROJECT_ID], makeProject({ scenes: [scene] }));
  render(
    <QueryClientProvider client={queryClient}>
      <ImageVersionHistory
        projectId={PROJECT_ID}
        scene={scene}
        sceneNumber={1}
        aspectRatio="16:9"
        isDisabled={isDisabled}
        onRestored={onRestored}
      />
    </QueryClientProvider>,
  );
  return { queryClient, onRestored };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ImageVersionHistory", () => {
  it("loads versions only when opened and lists them newest first", async () => {
    versions = [v3Current, v2Failed, v1Draft];
    const api = mockApi({ [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }) });
    renderHistory();

    const toggle = screen.getByRole("button", { name: "Versions" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(api.calls).toHaveLength(0);

    fireEvent.click(toggle);

    const list = await screen.findByRole("list", { name: "Versions (3)" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((item) => within(item).getByText(/^Version \d$/).textContent)).toEqual([
      "Version 3",
      "Version 2",
      "Version 1",
    ]);
    expect(within(items[0]).getByText("Current")).toBeInTheDocument();
    expect(within(items[1]).getByText("No image")).toBeInTheDocument();
    expect(within(items[2]).getByText(/Made from a different prompt/)).toBeInTheDocument();
    const thumbnail = within(items[2]).getByRole("img", { name: "Scene 1 image, version 1" });
    expect(thumbnail).toHaveAttribute("loading", "lazy");
    expect(thumbnail).toHaveAttribute("sizes", "96px");
    expect(screen.getByRole("button", { name: "Versions (3)" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("offers restore only for older finished versions", async () => {
    versions = [v3Current, v2Failed, v1Draft];
    mockApi({ [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }) });
    renderHistory();

    fireEvent.click(screen.getByRole("button", { name: "Versions" }));
    await screen.findByRole("list");

    const restoreButtons = screen.getAllByRole("button", { name: /^Use version/ });
    expect(restoreButtons.map((button) => button.getAttribute("aria-label"))).toEqual([
      "Use version 1",
    ]);
  });

  it("compares an older image version with the current image", async () => {
    versions = [v3Current, { ...v1Draft, file_url: "/assets/images/image-1/file?v=1" }];
    mockApi({ [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }) });
    renderHistory();

    fireEvent.click(screen.getByRole("button", { name: "Versions" }));
    fireEvent.click(await screen.findByRole("button", { name: "Compare image version 1" }));

    expect(screen.getByText("Compare versions")).toBeInTheDocument();
    expect(screen.getByText("Current image")).toBeInTheDocument();
    expect(screen.getAllByText("Version 1")).toHaveLength(2);
  });

  it("restores a version, reports invalidations and reloads the history", async () => {
    versions = [v3Current, v2Failed, v1Draft];
    const response = deferred<void>();
    const restoredScene = sceneWith({ ...v1Draft, is_current: true, status: "pending_approval" });
    const result: SceneChangeRead = {
      scene: restoredScene,
      invalidations: [
        {
          item_type: "render",
          item_id: "render-1",
          reason: "image_changed",
          project_id: null,
          details: null,
        },
      ],
    };
    const api = mockApi({
      [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }),
      [`POST /scenes/${SCENE_ID}/images/image-1/restore`]: async () => {
        await response.promise;
        versions = [
          { ...v3Current, is_current: false, status: "draft" },
          v2Failed,
          { ...v1Draft, is_current: true, status: "pending_approval" },
        ];
        return result;
      },
      [`GET ${PROJECT_PATH}`]: () => makeProject({ scenes: [restoredScene] }),
      "GET /projects": () => ({ projects: [] }),
    });
    const { queryClient, onRestored } = renderHistory();

    fireEvent.click(screen.getByRole("button", { name: "Versions" }));
    fireEvent.click(await screen.findByRole("button", { name: "Use version 1" }));

    expect(await screen.findByRole("button", { name: "Use version 1" })).toBeDisabled();
    expect(screen.getByText("Restoring…")).toBeInTheDocument();
    response.resolve();

    await waitFor(() => expect(onRestored).toHaveBeenCalledWith(result));
    await waitFor(() => expect(api.callsTo("GET", `/scenes/${SCENE_ID}/images`)).toHaveLength(2));
    expect(await screen.findByRole("button", { name: "Use version 3" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Use version 1" })).not.toBeInTheDocument();
    const cached = queryClient.getQueryData<{ scenes: SceneRead[] }>(["projects", PROJECT_ID]);
    expect(cached?.scenes[0].current_image?.id).toBe("image-1");
  });

  it("shows a restore conflict and keeps the list", async () => {
    versions = [v3Current, v1Draft];
    mockApi({
      [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }),
      [`POST /scenes/${SCENE_ID}/images/image-1/restore`]: () =>
        new Response(
          JSON.stringify({
            error: {
              code: "invalid_transition",
              message: "A version is already being generated; wait until it finishes.",
              details: {},
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        ),
    });
    const { onRestored } = renderHistory();

    fireEvent.click(screen.getByRole("button", { name: "Versions" }));
    fireEvent.click(await screen.findByRole("button", { name: "Use version 1" }));

    expect(
      await screen.findByText("A version is already being generated; wait until it finishes."),
    ).toBeInTheDocument();
    expect(onRestored).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Use version 1" })).toBeEnabled();
  });

  it("disables restore while blocked", async () => {
    versions = [v3Current, v1Draft];
    mockApi({ [`GET /scenes/${SCENE_ID}/images`]: () => ({ images: versions }) });
    renderHistory(vi.fn(), true);

    fireEvent.click(screen.getByRole("button", { name: "Versions" }));

    expect(await screen.findByRole("button", { name: "Use version 1" })).toBeDisabled();
  });
});
