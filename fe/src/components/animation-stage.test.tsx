import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ClipEstimateRead,
  ContentStatus,
  JobRead,
  ProjectRead,
  SceneRead,
  VideoPricingRead,
} from "@/lib/api-client";
import {
  makeAudio,
  makeClip,
  makeImage,
  makeProject,
  makeScene,
  PROJECT_ID,
} from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { AnimationStage } from "./animation-stage";
import { UnsavedChangesProvider } from "./unsaved-changes";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;

let serverProject: ProjectRead;
/** The price per scene the server estimates now (it may change between requests). */
let sceneCost: number;

function scene(
  index: number,
  clipStatus: ContentStatus | null,
  motionPrompt = "Lava flows.",
): SceneRead {
  const id = `scene-${index + 1}`;
  return makeScene({
    id,
    position: index,
    narration: `Narration ${index + 1}`,
    script_status: "approved",
    motion_prompt: motionPrompt,
    current_image: makeImage({ id: `image-${index + 1}`, scene_id: id, status: "approved" }),
    current_clip:
      clipStatus === null
        ? null
        : makeClip({
            id: `clip-${index + 1}`,
            scene_id: id,
            status: clipStatus,
            file_url:
              clipStatus === "generating" ? null : `/assets/clips/clip-${index + 1}/file?v=1`,
          }),
  });
}

function animation(...scenes: SceneRead[]) {
  serverProject = makeProject({ stage: "animation", scenes });
}

function estimate(scope: string): ClipEstimateRead {
  const scenes = serverProject.scenes
    .filter(
      (item) =>
        scope === "all" ||
        item.current_clip === null ||
        ["draft", "failed"].includes(item.current_clip.status),
    )
    .map((item) => ({
      scene_id: item.id,
      provider: "gemini" as const,
      sources: [],
      needed_ms: 13300,
      segment_seconds: [8, 6],
      slowdown: 1,
      cost_usd: sceneCost,
      problem: null,
    }));
  return {
    provider: "runpod_wan",
    resolution: "720p",
    price_per_second_usd: 0.05,
    scenes,
    total_usd: Math.round(scenes.length * sceneCost * 100) / 100,
    ambience_total_usd: 0,
  };
}

/** `/video-pricing` of a server whose AI clips are Wan (billed by GPU time) or the free
 * placeholder, without lip-sync. */
function aiPricing(provider: "runpod_wan" | "placeholder", price: number): VideoPricingRead {
  return {
    ai: {
      provider,
      model: provider === "placeholder" ? "placeholder" : "wan-test",
      basis: provider === "placeholder" ? "free" : "compute",
      price_per_second_usd: price,
      max_segment_seconds: 8,
      is_platform: provider !== "placeholder",
      is_allowed: true,
      unavailable_reason: null,
    },
    lip_sync: null,
  };
}

function clipJob(index: number): JobRead {
  return {
    id: `job-${index + 1}`,
    job_type: "generate_clip",
    status: "queued",
    project_id: PROJECT_ID,
    series_id: null,
    target_id: `clip-new-${index + 1}`,
    attempts: 0,
    payload: {},
    result: null,
    estimated_cost_usd: sceneCost,
    error_message: null,
    started_at: null,
    finished_at: null,
  } as JobRead;
}

function conflict(code: string, message: string) {
  return new Response(JSON.stringify({ error: { code, message, details: {} } }), {
    status: 409,
    headers: { "Content-Type": "application/json" },
  });
}

function routes() {
  return {
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: [] }),
    [`GET ${PROJECT_PATH}/clips/estimate?scope=all`]: () => estimate("all"),
    [`GET ${PROJECT_PATH}/clips/estimate?scope=missing`]: () => estimate("missing"),
    [`GET ${PROJECT_PATH}/spending`]: () => ({
      spent_usd: 0,
      reserved_usd: null,
      limit_usd: null,
      remaining_usd: null,
    }),
    "GET /video-pricing": () => aiPricing("runpod_wan", 0.05),
    "GET /projects": () => ({ projects: [] }),
    "GET /audio-mix": () => ({
      ambient_level_db: -18,
      ambient_duck_db: -10,
      ambient_duck_ramp_ms: 150,
    }),
  };
}

function renderStage() {
  renderStageIn();
}

function renderStageIn() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <UnsavedChangesProvider>
        <AnimationStage projectId={PROJECT_ID} />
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
  sceneCost = 0.7;
  animation(scene(0, null), scene(1, null));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("AnimationStage", () => {
  it("shows each scene's plan and cost, and the total before generating", async () => {
    mockApi(routes());
    renderStage();

    const first = await sceneCard(1);
    expect(await first.findByText("8 s + 6 s")).toBeInTheDocument();
    expect(first.getAllByText("175 credits").length).toBeGreaterThan(0);
    expect(first.getByRole("button", { name: "Generate clip (175 credits)" })).toBeEnabled();
    expect(
      await screen.findByRole("button", { name: "Generate all clips (≈ 350 credits)" }),
    ).toBeEnabled();
    expect(
      screen.getByText(/Wan 2.2 · 720p · ≈ 750 credits a minute of clip \(GPU time\)/),
    ).toBeInTheDocument();
    expect(screen.getByText("0 of 2 approved")).toBeInTheDocument();
  });

  it("pays only the cost the user saw", async () => {
    const api = mockApi({
      ...routes(),
      [`POST ${PROJECT_PATH}/clips/generate`]: () => {
        serverProject = {
          ...serverProject,
          scenes: [scene(0, "generating"), scene(1, "generating")],
        };
        return { jobs: [clipJob(0), clipJob(1)] };
      },
    });
    renderStage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Generate all clips (≈ 350 credits)" }),
    );

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/clips/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/clips/generate`)[0].body).toEqual({
      include_existing: false,
      expected_cost_usd: 1.4,
    });
    expect(await (await sceneCard(2)).findByText("Generating clip…")).toBeInTheDocument();
  });

  it("shows the new price when it changed, and asks again", async () => {
    mockApi({
      ...routes(),
      [`POST ${PROJECT_PATH}/clips/generate`]: () => {
        sceneCost = 0.8;
        return conflict("cost_changed", "The clips now cost about $1.60, not $1.40.");
      },
    });
    renderStage();

    fireEvent.click(
      await screen.findByRole("button", { name: "Generate all clips (≈ 350 credits)" }),
    );

    expect(await screen.findByText("The price changed")).toBeInTheDocument();
    expect(
      await screen.findByRole("button", { name: "Generate all clips (≈ 400 credits)" }),
    ).toBeInTheDocument();
  });

  it("explains a refusal past the series' spending limit", async () => {
    mockApi({
      ...routes(),
      [`POST /scenes/scene-1/clip/regenerate`]: () =>
        conflict(
          "budget_exceeded",
          "This would cost about $0.70, but only $0.20 of the series' $5.00 limit is left.",
        ),
    });
    renderStage();

    const first = await sceneCard(1);
    fireEvent.click(await first.findByRole("button", { name: "Generate clip (175 credits)" }));

    expect(await first.findByText("Over the series' spending limit")).toBeInTheDocument();
    expect(first.getByText(/only \$0.20 of the series' \$5.00 limit is left/)).toBeInTheDocument();
  });

  it("needs a motion prompt before a scene can be animated", async () => {
    animation(scene(0, null, ""), scene(1, null));
    const promptJob = { ...clipJob(0), job_type: "generate_motion_prompts" } as JobRead;
    let activeJobs: JobRead[] = [];
    const api = mockApi({
      ...routes(),
      [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: activeJobs }),
      [`POST ${PROJECT_PATH}/motion-prompts/generate`]: () => {
        activeJobs = [promptJob];
        return promptJob;
      },
    });
    renderStage();

    const first = await sceneCard(1);
    expect(await first.findByText("Write a motion prompt first.")).toBeInTheDocument();
    expect(
      await first.findByRole("button", { name: "Generate clip (175 credits)" }),
    ).toBeDisabled();
    expect(
      await screen.findByRole("button", { name: "Generate all clips (≈ 350 credits)" }),
    ).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Write motion prompts" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/motion-prompts/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/motion-prompts/generate`)[0].body).toEqual({
      include_existing: false,
    });
    // The job writes them: the page says so instead of calling the scenes blocked.
    expect(await screen.findByRole("button", { name: "Writing motion prompts…" })).toBeDisabled();
    expect(
      screen.getByText(/Motion prompts are being written from the images/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Some scenes can't be animated yet/)).not.toBeInTheDocument();
  });

  it("rewrites one scene's motion prompt, asking first when its clip would go back to draft", async () => {
    animation(scene(0, "failed"), scene(1, "approved"));
    const promptJob = { ...clipJob(0), job_type: "generate_motion_prompts" } as JobRead;
    const api = mockApi({
      ...routes(),
      [`POST ${PROJECT_PATH}/motion-prompts/generate`]: () => promptJob,
    });
    renderStage();

    // Scene 2's clip is approved: asked first, nothing sent until confirmed.
    fireEvent.click(await (await sceneCard(2)).findByRole("button", { name: "Rewrite" }));
    expect(await screen.findByText(/This scene's clip goes back to draft/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api.callsTo("POST", `${PROJECT_PATH}/motion-prompts/generate`)).toHaveLength(0);

    // Scene 1's clip failed: written at once, only that scene.
    fireEvent.click(await (await sceneCard(1)).findByRole("button", { name: "Rewrite" }));
    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/motion-prompts/generate`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/motion-prompts/generate`)[0].body).toEqual({
      include_existing: true,
      scene_ids: ["scene-1"],
    });
  });

  it("asks for the clip's sound offer again once a rewrite has written its description", async () => {
    animation(scene(0, "draft"));
    let hasDescription = false;
    const promptJob = { ...clipJob(0), job_type: "generate_motion_prompts" } as JobRead;
    mockApi({
      ...routes(),
      "GET /video-pricing": () => ({
        ...aiPricing("runpod_wan", 0.05),
        ambience: {
          provider: "elevenlabs_sfx",
          model: "sfx-test",
          basis: "per_second",
          price_per_second_usd: 0.002,
          is_commercial_use_allowed: true,
          is_platform: true,
          is_allowed: true,
          unavailable_reason: null,
          is_automatic: false,
        },
      }),
      "GET /scenes/scene-1/clips/clip-1/ambience": () => ({
        provider: "elevenlabs_sfx",
        cost_usd: 0.02,
        can_generate: hasDescription,
        problem: hasDescription ? null : "no_prompt",
        has_ambience: false,
        latest_job: null,
      }),
      [`POST ${PROJECT_PATH}/motion-prompts/generate`]: () => {
        hasDescription = true;
        return promptJob;
      },
    });
    renderStage();

    const first = await sceneCard(1);
    expect(await first.findByText(/This scene has no sound description yet/)).toBeInTheDocument();
    fireEvent.click(first.getByRole("button", { name: "Rewrite" }));

    // The job leaves the active list on the next poll: the offer is read again.
    expect(
      await first.findByRole("button", { name: /^Generate sound/ }, { timeout: 4000 }),
    ).toBeEnabled();
    expect(first.queryByText(/This scene has no sound description yet/)).not.toBeInTheDocument();
  }, 10_000);

  it("hides the write button once every scene has a motion prompt", async () => {
    mockApi(routes());
    renderStage();

    expect(
      await screen.findByRole("button", { name: "Rewrite every motion prompt" }),
    ).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Write motion prompts" })).not.toBeInTheDocument();
  });

  it("warns when a motion prompt describes speech", async () => {
    animation(scene(0, null, "Ada speaks and Bo is chiming in."), scene(1, null));
    mockApi(routes());
    renderStage();

    expect(
      await (await sceneCard(1)).findByText(/describes speech \(speaks, chiming in\)/),
    ).toBeInTheDocument();
    expect((await sceneCard(2)).queryByText(/describes speech/)).not.toBeInTheDocument();
  });

  it("continues a failed clip, keeping its finished part, for the price shown", async () => {
    animation(scene(0, "failed"), scene(1, null));
    serverProject.scenes[0].current_clip = {
      ...serverProject.scenes[0].current_clip!,
      segment_seconds: [8, 6],
      error_message: "Veo failed: This model is currently experiencing high demand.",
    };
    const api = mockApi({
      ...routes(),
      "GET /scenes/scene-1/clips/clip-1/continue": () => ({
        can_continue: true,
        finished_segments: 1,
        total_segments: 2,
        remaining_seconds: 6,
        cost_usd: 0.3,
        problem: null,
      }),
      "POST /scenes/scene-1/clips/clip-1/continue": () => clipJob(0),
    });
    renderStage();

    const first = await sceneCard(1);
    expect(await first.findByText(/Parts finished and kept: 1 of 2/)).toBeInTheDocument();
    expect(first.getByText(/Google's video model is overloaded right now/)).toBeInTheDocument();
    fireEvent.click(first.getByRole("button", { name: "Continue (75 credits)" }));

    await waitFor(() =>
      expect(api.callsTo("POST", "/scenes/scene-1/clips/clip-1/continue")).toHaveLength(1),
    );
    expect(api.callsTo("POST", "/scenes/scene-1/clips/clip-1/continue")[0].body).toEqual({
      expected_cost_usd: 0.3,
    });
  });

  it("explains Google's quota refusal on a failed clip", async () => {
    animation(scene(0, "failed"), scene(1, null));
    serverProject.scenes[0].current_clip = {
      ...serverProject.scenes[0].current_clip!,
      error_message:
        "Veo rejected the request: Gemini HTTP 429: 429 RESOURCE_EXHAUSTED. You exceeded your current quota.",
    };
    mockApi(routes());
    renderStage();

    const first = await sceneCard(1);
    expect(await first.findByText(/Google's limit for Zoetale was reached/)).toBeInTheDocument();
    expect(first.queryByRole("link", { name: /AI Studio/ })).not.toBeInTheDocument();
    expect((await sceneCard(2)).queryByText(/reached a limit/)).not.toBeInTheDocument();
  });

  it("says when clips are test clips made without Wan", async () => {
    animation(scene(0, "pending_approval"), scene(1, null));
    serverProject.scenes[0].current_clip = {
      ...serverProject.scenes[0].current_clip!,
      provider: "placeholder",
    };
    mockApi({
      ...routes(),
      "GET /video-pricing": () => aiPricing("placeholder", 0),
    });
    renderStage();

    expect(await screen.findByText(/set VIDEO_PROVIDER=runpod_wan/)).toBeInTheDocument();
    expect(await (await sceneCard(1)).findByText(/Test clip: a slow zoom/)).toBeInTheDocument();
    expect((await sceneCard(2)).queryByText(/Test clip/)).not.toBeInTheDocument();
  });

  it("approves the clips and continues to render", async () => {
    animation(scene(0, "approved"), scene(1, "pending_approval"));
    const api = mockApi({
      ...routes(),
      [`POST /scenes/scene-2/clip/approve`]: () => {
        serverProject = { ...serverProject, scenes: [scene(0, "approved"), scene(1, "approved")] };
        return serverProject.scenes[1];
      },
      [`POST ${PROJECT_PATH}/advance`]: () => {
        serverProject = { ...serverProject, stage: "render" };
        return serverProject;
      },
    });
    renderStage();

    const continueButton = await screen.findByRole("button", { name: "Continue to render" });
    expect(continueButton).toBeDisabled();
    const second = await sceneCard(2);
    expect(second.getByLabelText("Scene 2 clip, version 1")).toBeInTheDocument();

    fireEvent.click(second.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(continueButton).toBeEnabled());
    fireEvent.click(continueButton);

    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledWith(`/app${PROJECT_PATH}/render`));
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("saves an edited motion prompt", async () => {
    const api = mockApi({
      ...routes(),
      [`PATCH /scenes/scene-1`]: (call) => {
        const { motion_prompt: motionPrompt } = call.body as { motion_prompt: string };
        const updated = { ...serverProject.scenes[0], motion_prompt: motionPrompt };
        serverProject = { ...serverProject, scenes: [updated, serverProject.scenes[1]] };
        return { scene: updated, invalidations: [] };
      },
    });
    renderStage();

    const first = await sceneCard(1);
    fireEvent.change(first.getByLabelText("Motion prompt"), {
      target: { value: "The lava bubbles." },
    });
    fireEvent.click(first.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    expect(api.callsTo("PATCH", "/scenes/scene-1")[0].body).toEqual({
      motion_prompt: "The lava bubbles.",
    });
  });

  it("previews a clip with its voiceover by default, without a dropped ambience", async () => {
    const withAudio = {
      ...scene(0, "pending_approval"),
      current_audio: makeAudio({
        id: "audio-1",
        scene_id: "scene-1",
        status: "approved",
        duration_ms: 5000,
      }),
    };
    animation(withAudio, scene(1, "pending_approval"));
    mockApi(routes());
    renderStage();

    const first = await sceneCard(1);
    const video = first.getByLabelText("Scene 1 clip, version 1, with voiceover");
    expect(video).toHaveProperty("muted", true);
    expect(first.getByRole("button", { name: "With voiceover" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(first.getByRole("button", { name: "Play" })).toBeInTheDocument();
    expect(first.getByRole("slider", { name: "Position in the scene" })).toHaveAttribute(
      "max",
      "5300",
    );
    expect(first.getByText(/The clip's own sound is not used in this scene/)).toBeInTheDocument();

    fireEvent.click(first.getByRole("button", { name: "Clip only" }));

    expect(first.getByLabelText("Scene 1 clip, version 1")).toBeInTheDocument();
    expect(first.queryByRole("slider")).not.toBeInTheDocument();

    // Without approved audio there is only the clip.
    const second = await sceneCard(2);
    expect(second.queryByRole("button", { name: "With voiceover" })).not.toBeInTheDocument();
    expect(second.getByLabelText("Scene 2 clip, version 1")).toBeInTheDocument();
  });

  it("plays a kept ambience in the preview", async () => {
    const kept = {
      ...scene(0, "pending_approval"),
      ambient_mode: "keep" as const,
      current_audio: makeAudio({
        id: "audio-1",
        scene_id: "scene-1",
        status: "approved",
        duration_ms: 5000,
      }),
    };
    kept.current_clip = {
      ...kept.current_clip!,
      ambience_url: "/assets/clips/clip-1/file?v=1&kind=ambience",
    };
    animation(kept);
    mockApi(routes());
    const { container } = renderStageIn();

    const first = await sceneCard(1);
    expect(await first.findByText(/plays quietly under the voices/)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        container.querySelector('audio[src$="/assets/clips/clip-1/file?v=1&kind=ambience"]'),
      ).not.toBeNull(),
    );
  });

  it("warns that an older Veo clip's kept sound may hold Veo's own voices", async () => {
    const withSound = (
      index: number,
      mode: "keep" | "drop" | null,
      provider: "gemini" | "upload",
    ): SceneRead => {
      const item = scene(index, "pending_approval");
      return {
        ...item,
        ambient_mode: mode,
        current_clip: {
          ...item.current_clip!,
          provider,
          ambience_url: `/assets/clips/c${index}?kind=ambience`,
        },
      };
    };
    serverProject = makeProject({
      stage: "animation",
      mouth_motion: "talking",
      ambient_mode: "keep",
      scenes: [
        withSound(0, null, "gemini"),
        withSound(1, "drop", "gemini"),
        withSound(2, null, "upload"),
      ],
    });
    mockApi(routes());
    renderStage();

    const veoVoices = /Veo made voices of its own/;
    expect(await (await sceneCard(1)).findByText(veoVoices)).toBeInTheDocument();
    expect((await sceneCard(2)).queryByText(veoVoices)).not.toBeInTheDocument();
    // An uploaded clip's sound is the user's own: no warning.
    expect((await sceneCard(3)).queryByText(veoVoices)).not.toBeInTheDocument();
  });

  it("keeps or drops a scene's clip sound and shows what went back to draft", async () => {
    animation(scene(0, "approved"));
    const api = mockApi({
      ...routes(),
      "PATCH /scenes/scene-1": () => {
        serverProject = {
          ...serverProject,
          scenes: [{ ...serverProject.scenes[0], ambient_mode: "keep" }],
        };
        return {
          scene: serverProject.scenes[0],
          invalidations: [
            {
              item_type: "render",
              item_id: "render-1",
              reason: "ambience_changed",
              project_id: null,
              details: null,
            },
          ],
        };
      },
    });
    renderStage();

    const first = await sceneCard(1);
    const select = first.getByLabelText("Clip sound");
    expect(select).toHaveValue("default");
    expect(first.getByRole("option", { name: "Default (drop)" })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "keep" } });

    await waitFor(() => expect(api.callsTo("PATCH", "/scenes/scene-1")).toHaveLength(1));
    expect(api.callsTo("PATCH", "/scenes/scene-1")[0]?.body).toEqual({ ambient_mode: "keep" });
    expect(
      await screen.findByText(/Final video: the clip's own sound under the voices changed/),
    ).toBeInTheDocument();
  });

  it("restores the ambience of an older clip for free", async () => {
    const older = scene(0, "approved");
    older.current_clip = { ...older.current_clip!, can_restore_ambience: true };
    animation(older);
    const api = mockApi({
      ...routes(),
      "POST /scenes/scene-1/clips/clip-1/ambience/restore": () => ({
        ...clipJob(0),
        job_type: "restore_ambience",
        target_id: "clip-1",
        estimated_cost_usd: null,
      }),
    });
    renderStage();

    const first = await sceneCard(1);
    expect(first.getByText("This clip has no sound of its own.")).toBeInTheDocument();
    fireEvent.click(first.getByRole("button", { name: "Restore ambience (free)" }));

    await waitFor(() =>
      expect(api.callsTo("POST", "/scenes/scene-1/clips/clip-1/ambience/restore")).toHaveLength(1),
    );
  });
});
