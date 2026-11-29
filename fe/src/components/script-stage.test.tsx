import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ProjectRead, SceneRead } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { deferred, mockApi, type ApiCall } from "@/test/mock-api";
import { mockRouter } from "@/test/router";
import { ToastProvider } from "./ui/toast";

import { ScriptStage } from "./script-stage";
import { UnsavedChangesProvider } from "./unsaved-changes";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;

let serverProject: ProjectRead;

function serverScene(sceneId: string): SceneRead {
  const scene = serverProject.scenes.find((item) => item.id === sceneId);
  if (!scene) {
    throw new Error(`No scene ${sceneId}`);
  }
  return scene;
}

function setServerScene(scene: SceneRead) {
  serverProject = {
    ...serverProject,
    scenes: serverProject.scenes.map((item) => (item.id === scene.id ? scene : item)),
  };
}

/** Applies a PATCH like the backend: edited text goes back to review. */
function applyPatch(call: ApiCall) {
  const sceneId = call.path.split("/")[2];
  const changes = call.body as Partial<SceneRead>;
  const scene = { ...serverScene(sceneId), ...changes, script_status: "pending_approval" as const };
  setServerScene(scene);
  return { scene, invalidations: [] };
}

function approveOnServer(call: ApiCall) {
  const sceneId = call.path.split("/")[2];
  const scene = { ...serverScene(sceneId), script_status: "approved" as const };
  setServerScene(scene);
  return scene;
}

function baseRoutes() {
  return {
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: [] }),
    "GET /projects": () => ({ projects: [] }),
  };
}

function renderStage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <UnsavedChangesProvider>
          <ScriptStage projectId={PROJECT_ID} />
        </UnsavedChangesProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  return queryClient;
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
  serverProject = makeProject({
    scenes: [
      makeScene({ id: "scene-1", position: 0, narration: "Old narration 1" }),
      makeScene({ id: "scene-2", position: 1, narration: "Old narration 2" }),
    ],
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ScriptStage: approving never uses old text", () => {
  it("saves unsaved edits first and approves only after the save finishes", async () => {
    const patchResponse = deferred<void>();
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": async (call) => {
        await patchResponse.promise;
        return applyPatch(call);
      },
      "POST /scenes/scene-1/script/approve": approveOnServer,
    });
    renderStage();
    const card = await sceneCard(1);

    fireEvent.change(card.getByLabelText("Narration"), { target: { value: "New narration" } });
    fireEvent.click(card.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    expect(api.callsTo("PATCH", "/scenes/scene-1")[0].body).toEqual({
      narration: "New narration",
    });
    expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(0);
    expect(card.getByRole("button", { name: "Saving…" })).toBeDisabled();

    await act(async () => patchResponse.resolve());

    await waitFor(() => expect(card.getByText("Approved")).toBeInTheDocument());
    const paths = api.calls.map((call) => `${call.method} ${call.path}`);
    expect(paths.indexOf("PATCH /scenes/scene-1")).toBeLessThan(
      paths.indexOf("POST /scenes/scene-1/script/approve"),
    );
    expect(serverScene("scene-1")).toMatchObject({
      narration: "New narration",
      script_status: "approved",
    });
  });

  it("waits for a save already in flight (blur) instead of approving early", async () => {
    const patchResponse = deferred<void>();
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": async (call) => {
        await patchResponse.promise;
        return applyPatch(call);
      },
      "POST /scenes/scene-1/script/approve": approveOnServer,
    });
    renderStage();
    const card = await sceneCard(1);
    const narration = card.getByLabelText("Narration");

    fireEvent.change(narration, { target: { value: "Blurred text" } });
    fireEvent.blur(narration);
    fireEvent.click(card.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(0);

    await act(async () => patchResponse.resolve());

    await waitFor(() =>
      expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(1),
    );
    expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1);
  });

  it("does not approve when the save fails", async () => {
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": () =>
        new Response(
          JSON.stringify({
            error: {
              code: "invalid_transition",
              message: "Wait for the render to finish.",
              details: {},
            },
          }),
          { status: 409 },
        ),
      "POST /scenes/scene-1/script/approve": approveOnServer,
    });
    renderStage();
    const card = await sceneCard(1);

    fireEvent.change(card.getByLabelText("Narration"), { target: { value: "New narration" } });
    fireEvent.click(card.getByRole("button", { name: "Approve" }));

    expect(await card.findByText("Wait for the render to finish.")).toBeInTheDocument();
    expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(0);
    expect(card.getByLabelText("Narration")).toHaveValue("New narration");
  });

  it("Approve all saves every dirty scene before approving", async () => {
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-2": applyPatch,
      [`POST ${PROJECT_PATH}/script/approve`]: () => {
        serverProject = {
          ...serverProject,
          scenes: serverProject.scenes.map((scene) => ({ ...scene, script_status: "approved" })),
        };
        return serverProject;
      },
    });
    renderStage();
    const card = await sceneCard(2);

    fireEvent.change(card.getByLabelText("Image prompt"), { target: { value: "A new prompt" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve all" }));

    await waitFor(() => expect(screen.getByText("2 of 2 approved")).toBeInTheDocument());
    const paths = api.calls.map((call) => `${call.method} ${call.path}`);
    expect(paths.indexOf("PATCH /scenes/scene-2")).toBeGreaterThanOrEqual(0);
    expect(paths.indexOf("PATCH /scenes/scene-2")).toBeLessThan(
      paths.indexOf(`POST ${PROJECT_PATH}/script/approve`),
    );
    expect(serverScene("scene-2").image_prompt).toBe("A new prompt");
  });

  it("Continue saves edits first and does not advance when they need review", async () => {
    serverProject = {
      ...serverProject,
      scenes: serverProject.scenes.map((scene) => ({ ...scene, script_status: "approved" })),
    };
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": applyPatch,
      [`POST ${PROJECT_PATH}/advance`]: () => ({ ...serverProject, stage: "storyboard" }),
    });
    renderStage();
    const card = await sceneCard(1);

    fireEvent.change(card.getByLabelText("Narration"), { target: { value: "Changed" } });
    fireEvent.click(screen.getByRole("button", { name: "Continue to storyboard" }));

    expect(
      await screen.findByText("Your saved edits need review before continuing."),
    ).toBeInTheDocument();
    expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1);
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(0);
  });

  it("Continue advances when every scene is approved and nothing is unsaved", async () => {
    serverProject = {
      ...serverProject,
      scenes: serverProject.scenes.map((scene) => ({ ...scene, script_status: "approved" })),
    };
    const api = mockApi({
      ...baseRoutes(),
      [`POST ${PROJECT_PATH}/advance`]: () => {
        serverProject = { ...serverProject, stage: "storyboard" };
        return serverProject;
      },
    });
    renderStage();

    const continueButton = await screen.findByRole("button", { name: "Continue to storyboard" });
    expect(screen.getByText("2 of 2 approved")).toBeInTheDocument();
    fireEvent.click(continueButton);

    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith(`/app${PROJECT_PATH}/storyboard`),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("an image-prompt-only edit keeps an approved scene approved and skips approving", async () => {
    serverProject = {
      ...serverProject,
      scenes: serverProject.scenes.map((scene) => ({ ...scene, script_status: "approved" })),
    };
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": (call) => {
        const scene = { ...serverScene("scene-1"), ...(call.body as Partial<SceneRead>) };
        setServerScene(scene);
        return { scene, invalidations: [] };
      },
    });
    renderStage();
    const card = await sceneCard(1);

    fireEvent.change(card.getByLabelText("Image prompt"), { target: { value: "A new view" } });
    fireEvent.click(card.getByRole("button", { name: "Approve" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    await waitFor(() => expect(card.getByRole("button", { name: "Approve" })).toBeDisabled());
    expect(card.getByText("Approved")).toBeInTheDocument();
    expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(0);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("disables Continue until every scene is approved", async () => {
    mockApi(baseRoutes());
    renderStage();
    expect(await screen.findByRole("button", { name: "Continue to storyboard" })).toBeDisabled();
    expect(screen.getByText("0 of 2 approved")).toBeInTheDocument();
  });
});

describe("ScriptStage: refetches keep unsaved drafts", () => {
  it("never overwrites a dirty draft, but updates clean scenes", async () => {
    mockApi(baseRoutes());
    const queryClient = renderStage();
    const firstCard = await sceneCard(1);
    const secondCard = await sceneCard(2);

    fireEvent.change(firstCard.getByLabelText("Narration"), { target: { value: "My draft" } });

    setServerScene({ ...serverScene("scene-1"), narration: "Changed on the server" });
    setServerScene({ ...serverScene("scene-2"), narration: "Fresh server text" });
    await act(() => queryClient.refetchQueries({ queryKey: queryKeys.project(PROJECT_ID) }));

    await waitFor(() =>
      expect(secondCard.getByLabelText("Narration")).toHaveValue("Fresh server text"),
    );
    expect(firstCard.getByLabelText("Narration")).toHaveValue("My draft");
    expect(firstCard.getByText("Unsaved changes")).toBeInTheDocument();
  });

  it("keeps text typed while a save is in flight", async () => {
    const patchResponse = deferred<void>();
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": async (call) => {
        await patchResponse.promise;
        return applyPatch(call);
      },
    });
    renderStage();
    const card = await sceneCard(1);
    const narration = card.getByLabelText("Narration");

    fireEvent.change(narration, { target: { value: "First" } });
    fireEvent.blur(narration);
    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    fireEvent.change(narration, { target: { value: "First and more" } });

    await act(async () => patchResponse.resolve());

    await waitFor(() => expect(card.queryByText("Saving…")).not.toBeInTheDocument());
    expect(narration).toHaveValue("First and more");
    expect(card.getByText("Unsaved changes")).toBeInTheDocument();
  });
});

describe("ScriptStage: leaving with unsaved edits", () => {
  function dispatchBeforeUnload() {
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    return event;
  }

  it("warns on page unload only while a scene has unsaved edits", async () => {
    mockApi({ ...baseRoutes(), "PATCH /scenes/scene-1": applyPatch });
    renderStage();
    const card = await sceneCard(1);
    expect(dispatchBeforeUnload().defaultPrevented).toBe(false);

    fireEvent.change(card.getByLabelText("Narration"), { target: { value: "Unsaved" } });
    await waitFor(() => expect(dispatchBeforeUnload().defaultPrevented).toBe(true));

    fireEvent.click(card.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(card.queryByText("Unsaved changes")).not.toBeInTheDocument());
    await waitFor(() => expect(dispatchBeforeUnload().defaultPrevented).toBe(false));
  });
});

describe("ScriptStage: reordering", () => {
  it("disables ↑/↓ on every scene while a reorder request is in flight", async () => {
    const patchResponse = deferred<void>();
    const api = mockApi({
      ...baseRoutes(),
      "PATCH /scenes/scene-1": async () => {
        await patchResponse.promise;
        serverProject = {
          ...serverProject,
          scenes: [
            { ...serverScene("scene-2"), position: 0 },
            { ...serverScene("scene-1"), position: 1 },
          ],
        };
        return { scene: serverScene("scene-1"), invalidations: [] };
      },
    });
    renderStage();
    await sceneCard(1);

    fireEvent.click(screen.getByRole("button", { name: "Move scene 1 down" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    expect(api.callsTo("PATCH", "/scenes/scene-1")[0].body).toEqual({ position: 1 });
    for (const name of ["Move scene 1 down", "Move scene 2 up"]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }

    await act(async () => patchResponse.resolve());

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Move scene 1 down" })).toBeEnabled(),
    );
    const firstCard = await sceneCard(1);
    expect(firstCard.getByLabelText("Narration")).toHaveValue("Old narration 2");
  });
});
