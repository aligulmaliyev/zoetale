import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ContentStatus, JobRead, ProjectRead, SceneRead } from "@/lib/api-client";
import { makeImage, makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { deferred, mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { StoryboardStage } from "./storyboard-stage";
import { UnsavedChangesProvider } from "./unsaved-changes";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;

let serverProject: ProjectRead;

function scene(index: number, imageStatus: ContentStatus | null): SceneRead {
  const id = `scene-${index + 1}`;
  return makeScene({
    id,
    position: index,
    narration: `Narration ${index + 1}`,
    script_status: "approved",
    current_image:
      imageStatus === null
        ? null
        : makeImage({
            id: `image-${index + 1}`,
            scene_id: id,
            status: imageStatus,
            file_url:
              imageStatus === "generating" ? null : `/assets/images/image-${index + 1}/file?v=1`,
          }),
  });
}

function storyboard(...statuses: (ContentStatus | null)[]) {
  serverProject = makeProject({
    stage: "storyboard",
    scenes: statuses.map((status, index) => scene(index, status)),
  });
}

function imageJob(sceneIndex: number): JobRead {
  return {
    id: `job-${sceneIndex + 1}`,
    job_type: "generate_image",
    status: "queued",
    project_id: PROJECT_ID,
    target_id: `image-new-${sceneIndex + 1}`,
    attempts: 0,
    payload: {},
    error_message: null,
    started_at: null,
    finished_at: null,
    run_after: "2026-09-28T10:00:00Z",
    created_at: "2026-09-28T10:00:00Z",
    updated_at: "2026-09-28T10:00:00Z",
  } as JobRead;
}

function baseRoutes() {
  return {
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: [] }),
    "GET /projects": () => ({ projects: [] }),
  };
}

/** Queues like the backend: scene 1 alone until it is approved, unless skipping. */
function generateOnServer(call: { body: unknown }) {
  const { skip_reference: skipReference } = call.body as { skip_reference: boolean };
  const isAwaitingReference =
    !skipReference && serverProject.scenes[0].current_image?.status !== "approved";
  const queued = serverProject.scenes
    .map((item, index) => ({ item, index }))
    .filter(({ item, index }) => (isAwaitingReference ? index === 0 : true) && !item.current_image);
  serverProject = {
    ...serverProject,
    scenes: serverProject.scenes.map((item, index) =>
      queued.some((entry) => entry.index === index) ? scene(index, "generating") : item,
    ),
  };
  return {
    jobs: queued.map(({ index }) => imageJob(index)),
    is_awaiting_reference: isAwaitingReference,
  };
}

function renderStage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <UnsavedChangesProvider>
        <StoryboardStage projectId={PROJECT_ID} />
      </UnsavedChangesProvider>
    </QueryClientProvider>,
  );
}

async function sceneCard(number: number) {
  const heading = await screen.findByRole("heading", { name: `Scene ${number}` });
  const card = heading.closest("article");
  if (!card) {
    throw new Error("Scene card not found");
  }
  return within(card);
}

beforeEach(() => {
  storyboard(null, null, null);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe("StoryboardStage: scene 1 is the character reference", () => {
  it("step 1 generates only scene 1 and explains why", async () => {
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/images/generate`]: generateOnServer,
    });
    renderStage();

    expect(await screen.findByText("Step 1: generate scene 1")).toBeInTheDocument();
    expect(screen.getByText(/becomes the character reference/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Generate scene 1" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)[0].body).toEqual({
      skip_reference: false,
    });
    expect(await screen.findByText("Generating scene 1…")).toBeInTheDocument();
    expect((await sceneCard(1)).getByText("Generating image…")).toBeInTheDocument();
    expect((await sceneCard(2)).getByText("No image yet")).toBeInTheDocument();
  });

  it("step 2 waits for scene 1's approval and offers no generate button", async () => {
    storyboard("pending_approval", null, null);
    mockApi(baseRoutes());
    renderStage();

    expect(await screen.findByText("Step 2: approve scene 1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generate scene 1" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /remaining/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate all without a reference" })).toBeEnabled();
  });

  it("step 3 generates the remaining scenes after scene 1 is approved", async () => {
    storyboard("approved", null, "failed");
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/images/generate`]: generateOnServer,
    });
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: "Generate the remaining 2 scenes" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)[0].body).toEqual({
      skip_reference: false,
    });
    expect(screen.queryByRole("button", { name: "Generate all without a reference" })).toBeNull();
  });

  it("with the opt-in, approving scene 1 starts the remaining scenes", async () => {
    storyboard("pending_approval", null, null);
    const api = mockApi({
      ...baseRoutes(),
      "POST /scenes/scene-1/image/approve": () => {
        serverProject = {
          ...serverProject,
          scenes: serverProject.scenes.map((item, index) =>
            index === 0 ? scene(0, "approved") : item,
          ),
        };
        return serverProject.scenes[0];
      },
      [`POST ${PROJECT_PATH}/images/generate`]: generateOnServer,
    });
    renderStage();

    fireEvent.click(
      await screen.findByRole("checkbox", {
        name: "Start the remaining scenes as soon as I approve scene 1",
      }),
    );
    fireEvent.click((await sceneCard(1)).getByRole("button", { name: "Approve" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)[0].body).toEqual({
      skip_reference: false,
    });
  });

  it("without the opt-in, approving scene 1 queues nothing", async () => {
    storyboard("pending_approval", null, null);
    const api = mockApi({
      ...baseRoutes(),
      "POST /scenes/scene-1/image/approve": () => scene(0, "approved"),
      [`POST ${PROJECT_PATH}/images/generate`]: generateOnServer,
    });
    renderStage();

    fireEvent.click((await sceneCard(1)).getByRole("button", { name: "Approve" }));

    await waitFor(() =>
      expect(api.callsTo("POST", "/scenes/scene-1/image/approve")).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)).toHaveLength(0);
  });

  it("skipping the reference asks first, then queues every scene at once", async () => {
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/images/generate`]: generateOnServer,
    });
    renderStage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Generate all without a reference" }),
    );
    const dialog = screen.getByRole("alertdialog", {
      name: "Generate every image without a reference?",
    });
    expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Generate without reference" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/images/generate`)[0]?.body).toEqual({
        skip_reference: true,
      }),
    );
    await waitFor(async () =>
      expect((await sceneCard(3)).getByText("Generating image…")).toBeInTheDocument(),
    );
  });

  it("hides the generate panel once every scene has an image", async () => {
    storyboard("approved", "pending_approval");
    mockApi(baseRoutes());
    renderStage();

    await sceneCard(1);
    expect(screen.queryByText(/^Step \d/)).not.toBeInTheDocument();
  });
});

describe("StoryboardStage: review and continue", () => {
  it("approves an image and counts it", async () => {
    storyboard("approved", "pending_approval");
    mockApi({
      ...baseRoutes(),
      "POST /scenes/scene-2/image/approve": () => {
        serverProject = {
          ...serverProject,
          scenes: [serverProject.scenes[0], scene(1, "approved")],
        };
        return serverProject.scenes[1];
      },
    });
    renderStage();

    expect(await screen.findByText("1 of 2 approved")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue to voiceover" })).toBeDisabled();
    fireEvent.click((await sceneCard(2)).getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("2 of 2 approved")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue to voiceover" })).toBeEnabled();
  });

  it("Continue advances and opens the voiceover page", async () => {
    storyboard("approved", "approved");
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/advance`]: () => {
        serverProject = { ...serverProject, stage: "voiceover" };
        return serverProject;
      },
    });
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: "Continue to voiceover" }));

    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith(`/app${PROJECT_PATH}/voiceover`),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("Continue right after 'Approve all' waits for the approval, then advances", async () => {
    storyboard("pending_approval", "pending_approval");
    const approval = deferred<void>();
    const isEveryImageApproved = () =>
      serverProject.scenes.every((item) => item.current_image?.status === "approved");
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/images/approve`]: async () => {
        await approval.promise;
        serverProject = { ...serverProject, scenes: [scene(0, "approved"), scene(1, "approved")] };
        return serverProject;
      },
      // Like the server: refused while an image still waits for review.
      [`POST ${PROJECT_PATH}/advance`]: () => {
        if (!isEveryImageApproved()) {
          return new Response(
            JSON.stringify({
              error: { code: "invalid_transition", message: "Not approved.", details: {} },
            }),
            { status: 409, headers: { "Content-Type": "application/json" } },
          );
        }
        serverProject = { ...serverProject, stage: "voiceover" };
        return serverProject;
      },
    });
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: "Approve all 2 waiting" }));
    // Shown approved at once (optimistic), while the request is still on its way.
    const next = await screen.findByRole("button", { name: "Continue to voiceover" });
    await waitFor(() => expect(next).toBeEnabled());
    fireEvent.click(next);

    await new Promise((done) => setTimeout(done, 50));
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(0);
    expect(screen.queryByText(/still need/i)).not.toBeInTheDocument();

    approval.resolve();
    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith(`/app${PROJECT_PATH}/voiceover`),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("shows a regenerate conflict on the scene card", async () => {
    storyboard("approved", "pending_approval");
    mockApi({
      ...baseRoutes(),
      "POST /scenes/scene-2/image/regenerate": () =>
        new Response(
          JSON.stringify({
            error: {
              code: "invalid_transition",
              message: "The video is being rendered.",
              details: {},
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        ),
    });
    renderStage();

    const card = await sceneCard(2);
    fireEvent.click(card.getByRole("button", { name: "Regenerate" }));

    expect(await card.findByText("The video is being rendered.")).toBeInTheDocument();
  });

  it("enlarges an image in a lightbox that Escape closes", async () => {
    storyboard("approved", "pending_approval");
    mockApi(baseRoutes());
    renderStage();

    fireEvent.click((await sceneCard(2)).getByRole("button", { name: "Enlarge scene 2 image" }));
    const dialog = screen.getByRole("dialog", { name: "Scene 2" });
    const image = within(dialog).getByRole("img", { name: "Scene 2 image, version 1" });
    expect(image).toHaveAttribute("loading", "eager");
    expect(within(dialog).getByRole("button", { name: "Close" })).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("an edited prompt makes only its image stale; the script stays approved", async () => {
    storyboard("approved", "approved");
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-2": (call) => {
        const edited: SceneRead = {
          ...scene(1, "draft"),
          image_prompt: (call.body as { image_prompt: string }).image_prompt,
        };
        serverProject = { ...serverProject, scenes: [serverProject.scenes[0], edited] };
        return {
          scene: edited,
          invalidations: [
            { item_type: "image", item_id: "image-2", reason: "image_prompt_edited" },
          ],
        };
      },
      "POST /scenes/scene-2/image/regenerate": () => imageJob(1),
    });
    renderStage();

    const card = await sceneCard(2);
    fireEvent.click(card.getByRole("button", { name: "Edit prompt" }));
    fireEvent.change(card.getByLabelText("Image prompt"), {
      target: { value: "A calm lava lake" },
    });
    fireEvent.click(card.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Image: image prompt was edited")).toBeInTheDocument();
    expect(await card.findByText(/no longer matches its prompt/)).toBeInTheDocument();
    expect(screen.queryByText(/back at the Script stage/)).not.toBeInTheDocument();
    expect(card.queryByRole("button", { name: /approve prompt/i })).not.toBeInTheDocument();
    expect(screen.getByText("1 of 2 approved")).toBeInTheDocument();

    fireEvent.click(card.getByRole("button", { name: "Regenerate" }));
    await waitFor(() =>
      expect(api.callsTo("POST", "/scenes/scene-2/image/regenerate")).toHaveLength(1),
    );
    expect(api.calls.some((call) => call.path.includes("/script/approve"))).toBe(false);
  });
});
