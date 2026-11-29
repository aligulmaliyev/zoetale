import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ProjectRead, SceneRead } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { makeImage, makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { useApproveScriptAndResume } from "./use-approve-script-and-resume";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;

let serverProject: ProjectRead;

function sceneWithApprovedImage(id: string, scriptStatus: SceneRead["script_status"]) {
  return makeScene({
    id,
    script_status: scriptStatus,
    current_image: makeImage({ id: `image-${id}`, scene_id: id, status: "approved" }),
  });
}

/** Backend-like routes: approve a script, and advance one stage per call. */
function routes() {
  return {
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    "GET /projects": () => ({ projects: [] }),
    "POST /scenes/scene-1/script/approve": () => {
      const scene = { ...serverProject.scenes[0], script_status: "approved" as const };
      serverProject = { ...serverProject, scenes: [scene, ...serverProject.scenes.slice(1)] };
      return scene;
    },
    [`POST ${PROJECT_PATH}/advance`]: () => {
      const next = { script: "storyboard", storyboard: "voiceover" } as const;
      serverProject = {
        ...serverProject,
        stage: next[serverProject.stage as keyof typeof next],
      };
      return serverProject;
    },
  };
}

function renderResumeHook() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  queryClient.setQueryData(queryKeys.project(PROJECT_ID), serverProject);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return renderHook(() => useApproveScriptAndResume(PROJECT_ID), { wrapper });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useApproveScriptAndResume", () => {
  it("approves the script and advances back to the stage the user was on", async () => {
    serverProject = makeProject({
      stage: "script",
      scenes: [sceneWithApprovedImage("scene-1", "pending_approval")],
    });
    const api = mockApi(routes());
    const { result } = renderResumeHook();

    let finalStage: string | null = null;
    await act(async () => {
      finalStage = await result.current.mutateAsync({
        sceneId: "scene-1",
        resumeStage: "voiceover",
      });
    });

    expect(finalStage).toBe("voiceover");
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(2);
  });

  it("stops at the first stage whose gate is not met", async () => {
    serverProject = makeProject({
      stage: "script",
      scenes: [
        sceneWithApprovedImage("scene-1", "pending_approval"),
        { ...sceneWithApprovedImage("scene-2", "approved"), current_image: null },
      ],
    });
    const api = mockApi(routes());
    const { result } = renderResumeHook();

    let finalStage: string | null = null;
    await act(async () => {
      finalStage = await result.current.mutateAsync({
        sceneId: "scene-1",
        resumeStage: "voiceover",
      });
    });

    expect(finalStage).toBe("storyboard");
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("does not advance while another script still needs review", async () => {
    serverProject = makeProject({
      stage: "script",
      scenes: [
        sceneWithApprovedImage("scene-1", "pending_approval"),
        sceneWithApprovedImage("scene-2", "pending_approval"),
      ],
    });
    const api = mockApi(routes());
    const { result } = renderResumeHook();

    await act(async () => {
      await result.current.mutateAsync({ sceneId: "scene-1", resumeStage: "voiceover" });
    });

    expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(1);
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(0);
  });
});
