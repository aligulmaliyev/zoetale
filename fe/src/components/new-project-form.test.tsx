import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeProject } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { NewProjectForm } from "./new-project-form";

const VOICES = [
  {
    short_name: "Kore",
    locale: "multilingual",
    gender: null,
    friendly_name: "Kore (Firm)",
    description: "Firm",
  },
  {
    short_name: "Puck",
    locale: "multilingual",
    gender: null,
    friendly_name: "Puck (Upbeat)",
    description: "Upbeat",
  },
];

function routes(isGeminiAvailable: boolean) {
  return {
    "GET /tts-providers": () => ({
      providers: [
        {
          name: "gemini",
          is_available: isGeminiAvailable,
          unavailable_reason: isGeminiAvailable ? null : "GEMINI_API_KEY is not set.",
          is_default: true,
        },
      ],
    }),
    "GET /voices?provider=gemini&language=en-US": () => ({ provider: "gemini", voices: VOICES }),
    "POST /projects": () => makeProject(),
  };
}

function renderForm(template: ReturnType<typeof makeProject> | null = null) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <NewProjectForm template={template} />
    </QueryClientProvider>,
  );
}

function fillRequiredFields() {
  fireEvent.change(screen.getByRole("textbox", { name: "Title" }), {
    target: { value: "Mars" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Topic" }), {
    target: { value: "Life on Mars" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  mockRouter.push.mockReset();
});

describe("NewProjectForm with another project's settings", () => {
  it("starts from the settings and leaves the title and topic new", async () => {
    const api = mockApi(routes(true));
    renderForm(
      makeProject({
        title: "Old video",
        voice_name: "Puck",
        narration_style: "calm",
        aspect_ratio: "9:16",
        target_duration_seconds: 45,
        style_prompt: "watercolor",
        video_resolution: "1080p",
      }),
    );

    await screen.findByRole("radio", { name: /^Puck/ });
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue("");
    fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => expect(api.callsTo("POST", "/projects")).toHaveLength(1));
    expect(api.callsTo("POST", "/projects")[0].body).toMatchObject({
      title: "Mars",
      voice_name: "Puck",
      narration_style: "calm",
      aspect_ratio: "9:16",
      target_duration_seconds: 45,
      style_prompt: "watercolor",
      video_resolution: "1080p",
    });
  });
});

describe("NewProjectForm", () => {
  it("creates a project with the first Gemini voice and no narration style", async () => {
    const api = mockApi(routes(true));
    renderForm();

    await screen.findByRole("radio", { name: /^Kore/ });
    expect(screen.queryByRole("combobox", { name: "Voice provider" })).not.toBeInTheDocument();
    fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => expect(api.callsTo("POST", "/projects")).toHaveLength(1));
    const body = api.callsTo("POST", "/projects")[0].body as Record<string, unknown>;
    // M28: the provider is named; with only Gemini available there is nothing to choose.
    expect(body).toMatchObject({ voice_name: "Kore", narration_style: "", tts_provider: "gemini" });
    expect(screen.queryByRole("group", { name: "Voice provider" })).not.toBeInTheDocument();
  });

  it("creates a project with the chosen voice and narration style", async () => {
    const api = mockApi(routes(true));
    renderForm();

    await screen.findByRole("radio", { name: /^Puck/ });
    fireEvent.click(screen.getByRole("radio", { name: /^Puck/ }));
    fireEvent.change(screen.getByRole("textbox", { name: "Narration style" }), {
      target: { value: " calm documentary narrator " },
    });
    fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => expect(api.callsTo("POST", "/projects")).toHaveLength(1));
    expect(api.callsTo("POST", "/projects")[0].body).toMatchObject({
      voice_name: "Puck",
      narration_style: "calm documentary narrator",
    });
  });

  it("explains why no voice can be picked when Gemini TTS is unavailable", async () => {
    const api = mockApi(routes(false));
    renderForm();

    expect(
      await screen.findByText("Gemini TTS is unavailable: GEMINI_API_KEY is not set."),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole("group", { name: "Voice" })).queryAllByRole("radio"),
    ).toHaveLength(0);
    fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    expect(await screen.findByText("Choose a voice.")).toBeInTheDocument();
    expect(api.callsTo("POST", "/projects")).toHaveLength(0);
  });

  it("rejects a narration style that is too long", async () => {
    const api = mockApi(routes(true));
    renderForm();

    await screen.findByRole("radio", { name: /^Kore/ });
    fillRequiredFields();
    fireEvent.change(screen.getByRole("textbox", { name: "Narration style" }), {
      target: { value: "x".repeat(501) },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create project" }));

    expect(
      await screen.findByText("Keep the narration style under 500 characters."),
    ).toBeInTheDocument();
    expect(api.callsTo("POST", "/projects")).toHaveLength(0);
  });
});
