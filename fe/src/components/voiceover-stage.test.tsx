import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ContentStatus, JobRead, ProjectRead, SceneRead } from "@/lib/api-client";
import { makeAudio, makeImage, makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { UnsavedChangesProvider } from "./unsaved-changes";
import { ToastProvider } from "./ui/toast";
import { VoiceoverStage } from "./voiceover-stage";

const PROJECT_PATH = `/projects/${PROJECT_ID}`;
const SRT = "1\n00:00:00,000 --> 00:00:01,000\nSpoken words\n";
const GEMINI_VOICES = [
  {
    short_name: "Kore",
    locale: "en-US",
    gender: null,
    friendly_name: "Kore (Firm)",
    description: "Firm",
  },
  {
    short_name: "Puck",
    locale: "en-US",
    gender: null,
    friendly_name: "Puck (Upbeat)",
    description: "Upbeat",
  },
];
const GEMINI_MISSING_KEY = "GEMINI_API_KEY is not set.";

function ttsProviders(isGeminiAvailable: boolean) {
  return {
    providers: [
      {
        name: "gemini",
        is_available: isGeminiAvailable,
        unavailable_reason: isGeminiAvailable ? null : GEMINI_MISSING_KEY,
        is_default: true,
      },
    ],
  };
}

let serverProject: ProjectRead;

function scene(index: number, audioStatus: ContentStatus | null, version = 1): SceneRead {
  const id = `scene-${index + 1}`;
  const audioId = `audio-${index + 1}-v${version}`;
  return makeScene({
    id,
    position: index,
    narration: `Narration ${index + 1}`,
    script_status: "approved",
    current_image: makeImage({ id: `image-${index + 1}`, scene_id: id, status: "approved" }),
    current_audio:
      audioStatus === null
        ? null
        : makeAudio({
            id: audioId,
            scene_id: id,
            version,
            status: audioStatus,
            file_url:
              audioStatus === "generating" ? null : `/assets/audio/${audioId}/file?v=${version}`,
            subtitle_url:
              audioStatus === "generating"
                ? null
                : `/assets/audio/${audioId}/file?kind=subtitle&v=${version}`,
          }),
  });
}

function voiceover(...statuses: (ContentStatus | null)[]) {
  serverProject = makeProject({
    stage: "voiceover",
    scenes: statuses.map((status, index) => scene(index, status)),
  });
}

function audioJob(index: number): JobRead {
  return {
    id: `job-${index + 1}`,
    job_type: "generate_audio",
    status: "queued",
    project_id: PROJECT_ID,
    target_id: `audio-new-${index + 1}`,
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

function withScene(updated: SceneRead) {
  serverProject = {
    ...serverProject,
    scenes: serverProject.scenes.map((item) => (item.id === updated.id ? updated : item)),
  };
}

/** Backend-like routes for the voiceover page. */
function routes() {
  const subtitleRoutes = Object.fromEntries(
    [1, 2, 3].flatMap((number) =>
      [1, 2].map((version) => [
        `GET /assets/audio/audio-${number}-v${version}/file?kind=subtitle&v=${version}`,
        () => new Response(SRT),
      ]),
    ),
  );
  return {
    ...subtitleRoutes,
    [`GET ${PROJECT_PATH}`]: () => serverProject,
    [`GET ${PROJECT_PATH}/jobs?status=active`]: () => ({ jobs: [] }),
    "GET /projects": () => ({ projects: [] }),
    "GET /tts-providers": () => ttsProviders(true),
    "GET /voices?provider=gemini&language=en-US": () => ({
      provider: "gemini",
      voices: GEMINI_VOICES,
    }),
    [`GET /voice-replacements?project_id=${PROJECT_ID}`]: () => ({ replacements: [] }),
    // A voice or narration style change sends the existing audio to draft.
    [`PATCH ${PROJECT_PATH}`]: (call: { body: unknown }) => {
      const invalidations = serverProject.scenes
        .filter((item) => item.current_audio?.status === "approved")
        .map((item) => ({
          item_type: "audio",
          item_id: item.current_audio?.id ?? "",
          reason: "voice_changed",
        }));
      serverProject = {
        ...serverProject,
        ...(call.body as Partial<ProjectRead>),
        scenes: serverProject.scenes.map((item) => ({
          ...item,
          current_audio: item.current_audio && {
            ...item.current_audio,
            status: item.current_audio.status === "approved" ? "draft" : item.current_audio.status,
          },
        })),
      };
      return { ...serverProject, invalidations };
    },
    [`POST ${PROJECT_PATH}/audio/generate`]: (call: { body: unknown }) => {
      const { include_existing: includeExisting } = call.body as { include_existing: boolean };
      const queued = serverProject.scenes
        .map((item, index) => ({ item, index }))
        .filter(({ item }) => {
          const status = item.current_audio?.status;
          return includeExisting || !status || status === "draft" || status === "failed";
        });
      serverProject = {
        ...serverProject,
        stage: "voiceover",
        scenes: serverProject.scenes.map((item, index) =>
          queued.some((entry) => entry.index === index) ? scene(index, "generating", 2) : item,
        ),
      };
      return { jobs: queued.map(({ index }) => audioJob(index)) };
    },
    "PATCH /scenes/scene-1": (call: { body: unknown }) => {
      const { narration } = call.body as { narration: string };
      const current = serverProject.scenes[0];
      const updated: SceneRead = {
        ...current,
        narration,
        script_status: "pending_approval",
        current_audio: current.current_audio && { ...current.current_audio, status: "draft" },
      };
      withScene(updated);
      serverProject = { ...serverProject, stage: "script" };
      return {
        scene: updated,
        invalidations: [
          { item_type: "audio", item_id: "audio-1-v1", reason: "narration_edited" },
          { item_type: "project_stage", item_id: PROJECT_ID, reason: "narration_edited" },
        ],
      };
    },
    "POST /scenes/scene-1/script/approve": () => {
      const updated = { ...serverProject.scenes[0], script_status: "approved" as const };
      withScene(updated);
      return updated;
    },
    ...Object.fromEntries(
      [1, 2, 3].map((number) => [
        `POST /scenes/scene-${number}/audio/approve`,
        () => {
          const current = serverProject.scenes[number - 1];
          const updated: SceneRead = {
            ...current,
            current_audio: current.current_audio && {
              ...current.current_audio,
              status: "approved",
            },
          };
          withScene(updated);
          return updated;
        },
      ]),
    ),
    [`POST ${PROJECT_PATH}/advance`]: () => {
      const next = {
        script: "storyboard",
        storyboard: "voiceover",
        voiceover: "animation",
      } as const;
      serverProject = { ...serverProject, stage: next[serverProject.stage as keyof typeof next] };
      return serverProject;
    },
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
          <VoiceoverStage projectId={PROJECT_ID} />
        </UnsavedChangesProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

/** M36: the narrator's voice, style, and pronunciations live in the "Narrator" dialog. */
async function openNarrator() {
  fireEvent.click(await screen.findByRole("button", { name: "Narrator" }));
  return screen.findByRole("dialog");
}

async function sceneRow(number: number) {
  const heading = await screen.findByRole("heading", { name: `Scene ${number}` });
  const row = heading.closest("article");
  if (!row) {
    throw new Error("Scene row not found");
  }
  return within(row);
}

beforeEach(() => {
  voiceover("approved", "pending_approval");
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("VoiceoverStage", () => {
  it("lists each scene with its audio and the approval summary", async () => {
    mockApi(routes());
    renderStage();

    const first = await sceneRow(1);
    expect(first.getByText("Narration 1")).toBeInTheDocument();
    expect(first.getByText("Approved")).toBeInTheDocument();
    const second = await sceneRow(2);
    expect(second.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getAllByText("1 of 2 approved").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Continue to animation" })).toBeDisabled();
  });

  it("queues audio only for scenes lacking it", async () => {
    voiceover("approved", null, "failed");
    const api = mockApi(routes());
    renderStage();

    fireEvent.click(await screen.findByRole("button", { name: "Generate audio for 2 scenes" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `${PROJECT_PATH}/audio/generate`)).toEqual([
        expect.objectContaining({ body: { include_existing: false } }),
      ]),
    );
    expect(await screen.findByText("2 audio tracks are being generated.")).toBeInTheDocument();
  });

  describe("voice change", () => {
    it("saves the new voice and regenerates all audio after confirmation", async () => {
      const api = mockApi(routes());
      renderStage();
      await openNarrator();

      const puck = await screen.findByRole("radio", { name: /^Puck/ });
      expect(screen.getByRole("radio", { name: /^Kore/ })).toBeChecked();
      const save = screen.getByRole("button", { name: "Change voice" });
      expect(save).toBeDisabled();

      fireEvent.click(puck);
      fireEvent.click(save);

      await waitFor(() =>
        expect(api.callsTo("PATCH", PROJECT_PATH)).toEqual([
          expect.objectContaining({
            body: { voice_name: "Puck" },
          }),
        ]),
      );
      expect(await screen.findByText("Voice changed to Puck (Upbeat)")).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: /^Puck/ })).toBeChecked();

      fireEvent.click(
        screen.getByRole("button", { name: "Regenerate all audio with the new voice" }),
      );
      const dialog = await screen.findByRole("alertdialog", { name: "Regenerate all audio?" });
      expect(api.callsTo("POST", `${PROJECT_PATH}/audio/generate`)).toHaveLength(0);
      fireEvent.click(within(dialog).getByRole("button", { name: "Regenerate all" }));

      await waitFor(() =>
        expect(api.callsTo("POST", `${PROJECT_PATH}/audio/generate`)).toEqual([
          expect.objectContaining({ body: { include_existing: true } }),
        ]),
      );
      await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
      expect(await screen.findByText("2 audio tracks are being generated.")).toBeInTheDocument();
      expect(screen.queryByText("Voice changed to Puck (Upbeat)")).not.toBeInTheDocument();
      expect(await screen.findAllByText("Generating audio…")).toHaveLength(2);
    });

    it("regenerates nothing when the dialog is cancelled", async () => {
      const api = mockApi(routes());
      renderStage();
      await openNarrator();

      const puck = await screen.findByRole("radio", { name: /^Puck/ });
      fireEvent.click(puck);
      fireEvent.click(screen.getByRole("button", { name: "Change voice" }));
      fireEvent.click(
        await screen.findByRole("button", { name: "Regenerate all audio with the new voice" }),
      );
      fireEvent.click(
        within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel" }),
      );

      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
      expect(api.callsTo("POST", `${PROJECT_PATH}/audio/generate`)).toHaveLength(0);
      expect(screen.getByText("Voice changed to Puck (Upbeat)")).toBeInTheDocument();
    });

    it("offers no regeneration when no scene has audio yet", async () => {
      voiceover(null, null);
      const api = mockApi(routes());
      renderStage();
      await openNarrator();

      const puck = await screen.findByRole("radio", { name: /^Puck/ });
      fireEvent.click(puck);
      fireEvent.click(screen.getByRole("button", { name: "Change voice" }));

      await waitFor(() => expect(api.callsTo("PATCH", PROJECT_PATH)).toHaveLength(1));
      await waitFor(() => expect(screen.getByRole("radio", { name: /^Puck/ })).toBeChecked());
      expect(
        screen.queryByRole("button", { name: "Regenerate all audio with the new voice" }),
      ).not.toBeInTheDocument();
    });

    it("shows a failed voice change", async () => {
      const api = mockApi({
        ...routes(),
        [`PATCH ${PROJECT_PATH}`]: () =>
          new Response(
            JSON.stringify({
              error: { code: "invalid_transition", message: "Nope.", details: {} },
            }),
            { status: 409 },
          ),
      });
      renderStage();
      await openNarrator();

      const puck = await screen.findByRole("radio", { name: /^Puck/ });
      fireEvent.click(puck);
      fireEvent.click(screen.getByRole("button", { name: "Change voice" }));

      expect(await screen.findByText("Nope.")).toBeInTheDocument();
      expect(api.callsTo("PATCH", PROJECT_PATH)).toHaveLength(1);
      expect(screen.queryByText(/Voice changed/)).not.toBeInTheDocument();
    });
  });

  describe("Gemini TTS", () => {
    it("offers no provider choice", async () => {
      mockApi(routes());
      renderStage();
      await openNarrator();

      await screen.findByRole("radio", { name: /^Puck/ });
      expect(screen.queryByRole("combobox", { name: "Voice provider" })).not.toBeInTheDocument();
    });

    it("warns when Gemini TTS is not available", async () => {
      mockApi({ ...routes(), "GET /tts-providers": () => ttsProviders(false) });
      renderStage();
      await openNarrator();

      expect(await screen.findByText("Gemini TTS is not available")).toBeInTheDocument();
      expect(
        screen.getByText(`Gemini TTS is unavailable: ${GEMINI_MISSING_KEY}`),
      ).toBeInTheDocument();
      // The saved voice stays shown (as a custom entry: the voice list is unavailable).
      expect(screen.getByRole("radio", { name: /^Kore/ })).toBeChecked();
    });

    it("shows the project's voice replacements until they are dismissed", async () => {
      let replacements = [
        {
          id: "r-1",
          series_id: null,
          project_id: PROJECT_ID,
          character_id: null,
          character_name: null,
          previous_voice: "en-US-AriaNeural",
          new_voice: "Kore",
          reason: "edge_tts_removed",
          created_at: "2026-09-30T12:00:00Z",
        },
      ];
      const api = mockApi({
        ...routes(),
        [`GET /voice-replacements?project_id=${PROJECT_ID}`]: () => ({ replacements }),
        "POST /voice-replacements/r-1/dismiss": () => {
          replacements = [];
          return undefined;
        },
      });
      renderStage();

      expect(await screen.findByText("Narrator: en-US-AriaNeural → Kore")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Got it" }));

      await waitFor(() =>
        expect(screen.queryByText("Narrator: en-US-AriaNeural → Kore")).not.toBeInTheDocument(),
      );
      expect(api.callsTo("POST", "/voice-replacements/r-1/dismiss")).toHaveLength(1);
    });
  });

  describe("narration style", () => {
    it("saves the style and offers regenerating all audio with it", async () => {
      const api = mockApi(routes());
      renderStage();
      await openNarrator();

      const style = await screen.findByRole("textbox", { name: "Narration style" });
      fireEvent.change(style, { target: { value: "  calm documentary narrator  " } });
      fireEvent.click(screen.getByRole("button", { name: "Save style" }));

      await waitFor(() =>
        expect(api.callsTo("PATCH", PROJECT_PATH)).toEqual([
          expect.objectContaining({ body: { narration_style: "calm documentary narrator" } }),
        ]),
      );
      expect(await screen.findByText("Narration style changed")).toBeInTheDocument();
      fireEvent.click(
        screen.getByRole("button", { name: "Regenerate all audio with the new style" }),
      );
      fireEvent.click(
        within(await screen.findByRole("alertdialog")).getByRole("button", {
          name: "Regenerate all",
        }),
      );

      await waitFor(() =>
        expect(api.callsTo("POST", `${PROJECT_PATH}/audio/generate`)).toEqual([
          expect.objectContaining({ body: { include_existing: true } }),
        ]),
      );
      await waitFor(() =>
        expect(screen.queryByText("Narration style changed")).not.toBeInTheDocument(),
      );
      expect(screen.getByRole("button", { name: "Save style" })).toBeDisabled();
    });

    it("rejects a style that is too long without saving", async () => {
      const api = mockApi(routes());
      renderStage();
      await openNarrator();

      const style = await screen.findByRole("textbox", { name: "Narration style" });
      fireEvent.change(style, { target: { value: "x".repeat(501) } });

      expect(
        screen.getByText("Keep the narration style under 500 characters."),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Save style" })).toBeDisabled();
      expect(api.callsTo("PATCH", PROJECT_PATH)).toHaveLength(0);
    });
  });

  describe("inline narration approval", () => {
    it("saves the edit, confirms the text, and resumes the voiceover stage", async () => {
      voiceover("approved", "approved");
      const api = mockApi(routes());
      renderStage();

      const first = await sceneRow(1);
      fireEvent.click(first.getByRole("button", { name: "Edit narration" }));
      fireEvent.change(first.getByRole("textbox", { name: "Narration" }), {
        target: { value: "A new narration." },
      });
      fireEvent.click(first.getByRole("button", { name: "Save" }));

      await waitFor(() =>
        expect(api.callsTo("PATCH", "/scenes/scene-1")).toEqual([
          expect.objectContaining({ body: { narration: "A new narration." } }),
        ]),
      );
      expect(
        await screen.findByText(/the project is back at the Script stage/),
      ).toBeInTheDocument();
      expect(await screen.findByText("Some items need review again")).toBeInTheDocument();
      expect(first.getByRole("button", { name: "Regenerate" })).toBeDisabled();

      fireEvent.click(first.getByRole("button", { name: "Confirm text" }));

      expect(
        await screen.findByText(
          "Text confirmed. Regenerate this scene's audio so the narration matches the new text.",
        ),
      ).toBeInTheDocument();
      expect(api.callsTo("POST", "/scenes/scene-1/script/approve")).toHaveLength(1);
      // script → storyboard → voiceover; never past the page's stage.
      expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(2);
      expect(serverProject.stage).toBe("voiceover");
      expect(screen.queryByText(/the project is back at the Script stage/)).not.toBeInTheDocument();
      await waitFor(() => expect(first.getByRole("button", { name: "Regenerate" })).toBeEnabled());
      expect(
        first.getByText("This audio no longer matches its narration. Regenerate it."),
      ).toBeInTheDocument();
      expect(mockRouter.push).not.toHaveBeenCalled();
    });

    it("saves an unsaved edit before confirming it", async () => {
      voiceover("approved", "approved");
      const api = mockApi(routes());
      renderStage();

      const first = await sceneRow(1);
      fireEvent.click(first.getByRole("button", { name: "Edit narration" }));
      fireEvent.change(first.getByRole("textbox", { name: "Narration" }), {
        target: { value: "Edited then confirmed." },
      });
      fireEvent.click(first.getByRole("button", { name: "Confirm text" }));

      await screen.findByText(/^Text confirmed\./);
      const patch = api.calls.findIndex((call) => call.method === "PATCH");
      const approve = api.calls.findIndex((call) => call.path === "/scenes/scene-1/script/approve");
      expect(patch).toBeGreaterThan(-1);
      expect(approve).toBeGreaterThan(patch);
      expect(serverProject.scenes[0].narration).toBe("Edited then confirmed.");
    });
  });

  it("continues to the animation stage once every audio is approved", async () => {
    const api = mockApi(routes());
    renderStage();

    const second = await sceneRow(2);
    const continueButton = screen.getByRole("button", { name: "Continue to animation" });
    expect(continueButton).toBeDisabled();

    fireEvent.click(second.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(continueButton).toBeEnabled());
    expect(api.callsTo("POST", "/scenes/scene-2/audio/approve")).toHaveLength(1);

    fireEvent.click(continueButton);

    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith(`/app${PROJECT_PATH}/animation`),
    );
    expect(api.callsTo("POST", `${PROJECT_PATH}/advance`)).toHaveLength(1);
  });

  it("highlights each row while Play all plays it, with its status", async () => {
    mockApi(routes());
    renderStage();
    await sceneRow(2);

    fireEvent.click(screen.getByRole("button", { name: "Play all" }));

    const first = await sceneRow(1);
    expect(first.getByText("Now playing")).toBeInTheDocument();
    expect(first.getByText("Approved")).toBeInTheDocument();

    fireEvent.ended(screen.getByTestId("play-all-audio"));

    const second = await sceneRow(2);
    await waitFor(() => expect(second.getByText("Now playing")).toBeInTheDocument());
    expect(second.getByText("Needs review")).toBeInTheDocument();
    expect(first.queryByText("Now playing")).not.toBeInTheDocument();
  });
});
