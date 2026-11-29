import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { VoiceRead } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";

import { VoiceGallery } from "./voice-gallery";

const SAMPLE_URL = "/voice-samples/Kore/file?language=az&v=placeholder";

function voice(name: string, description: string, sampleUrl: string | null = null): VoiceRead {
  return {
    short_name: name,
    locale: "multilingual",
    gender: null,
    friendly_name: `${name} (${description})`,
    description,
    sample_url: sampleUrl,
  };
}

const play = vi.fn(() => Promise.resolve());

beforeEach(() => {
  play.mockClear();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(play);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderGallery(
  voices: VoiceRead[],
  props: Partial<Parameters<typeof VoiceGallery>[0]> = {},
) {
  const onChange = vi.fn();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <VoiceGallery
        voices={voices}
        value="Kore"
        language="az-AZ"
        label="Voice"
        onChange={onChange}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onChange };
}

describe("VoiceGallery", () => {
  it("chooses a voice with its radio", () => {
    mockApi({});
    const { onChange } = renderGallery([voice("Kore", "Firm"), voice("Puck", "Upbeat")]);

    expect(screen.getByRole("radio", { name: /^Kore/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /^Puck/ }));
    expect(onChange).toHaveBeenCalledWith("Puck");
  });

  it("plays a stored sample at once", async () => {
    const api = mockApi({});
    renderGallery([voice("Kore", "Firm", SAMPLE_URL)]);

    fireEvent.click(screen.getByRole("button", { name: "Listen to Kore" }));

    await waitFor(() => expect(play).toHaveBeenCalledTimes(1));
    expect(api.calls).toHaveLength(0);
    expect(await screen.findByRole("button", { name: "Stop Kore" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("makes a missing sample, then plays it", async () => {
    let isStored = false;
    const job = {
      id: "job-1",
      job_type: "sample_voice",
      status: "succeeded",
      project_id: null,
      series_id: null,
      target_id: null,
    };
    const api = mockApi({
      "POST /voice-samples": () =>
        isStored
          ? { voice_name: "Puck", sample_url: SAMPLE_URL, job: null }
          : { voice_name: "Puck", sample_url: null, job: { ...job, status: "queued" } },
      "GET /jobs/job-1": () => {
        isStored = true;
        return job;
      },
    });
    renderGallery([voice("Kore", "Firm"), voice("Puck", "Upbeat")]);

    fireEvent.click(screen.getByRole("button", { name: "Listen to Puck" }));

    await waitFor(() => expect(play).toHaveBeenCalledTimes(1));
    expect(api.callsTo("POST", "/voice-samples")[0]?.body).toEqual({
      voice_name: "Puck",
      language: "az-AZ",
    });
    expect(api.callsTo("POST", "/voice-samples")).toHaveLength(2);
  });

  it("says why a sample can't be made", async () => {
    mockApi({
      "POST /voice-samples": () =>
        new Response(
          JSON.stringify({
            error: {
              code: "api_key_required",
              message: "Add your Gemini API key on the Account page.",
              details: {},
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        ),
    });
    renderGallery([voice("Kore", "Firm")]);

    fireEvent.click(screen.getByRole("button", { name: "Listen to Kore" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Account page/);
    expect(play).not.toHaveBeenCalled();
  });

  it("keeps a designed voice choosable without a sample", () => {
    mockApi({});
    renderGallery([voice("Kore", "Firm")], { value: "Kore", savedVoice: "voice_abc" });

    expect(screen.getByRole("radio", { name: /voice_abc/ })).not.toBeChecked();
    expect(screen.queryByRole("button", { name: "Listen to voice_abc" })).not.toBeInTheDocument();
  });
});

describe("VoiceGallery: ElevenLabs voices (M28)", () => {
  const charlie: VoiceRead = {
    short_name: "IKne3meq5aSn9XLyUdCD",
    locale: "",
    gender: "male",
    friendly_name: "Charlie",
    description: "deep, confident",
    sample_url: "https://example.test/charlie.mp3",
  };

  it("names each radio by the voice's name, never its ID", () => {
    mockApi({});
    renderGallery([charlie], { provider: "elevenlabs", value: charlie.short_name });

    const radio = screen.getByRole("radio", { name: "Charlie" });
    expect(radio).toBeChecked();
    expect(radio).toHaveAccessibleDescription("Deep · Confident");
    expect(screen.queryByRole("radio", { name: /IKne3meq5aSn9XLyUdCD/ })).not.toBeInTheDocument();
  });

  it("does not show a saved voice by its ID while the voices are loading", () => {
    mockApi({});
    renderGallery([], { provider: "elevenlabs", value: charlie.short_name });

    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });
});
