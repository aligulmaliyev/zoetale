import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SeriesRead, VoiceCandidateRead } from "@/lib/api-client";
import { makeCharacter, makeSeries } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { DesignedVoicesCount } from "./series-settings";
import { VoiceDesignPanel } from "./voice-design-panel";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ada = makeCharacter({ id: "ada", name: "Ada", voice_name: "Puck" });
const STATUS = {
  is_available: true,
  unavailable_reason: null,
  stored_count: 12,
  max_stored_voices: 200,
  max_candidates_per_character: 3,
  candidate_max_age_days: 7,
};

function candidate(id: string, prompt: string): VoiceCandidateRead {
  return {
    id,
    character_id: "ada",
    voice_id: `voice_${id}`,
    prompt,
    sample_url: `/characters/ada/voice/candidates/${id}/sample`,
    created_at: "2026-09-30T10:00:00Z",
    expires_at: "2026-10-07T10:00:00Z",
  };
}

function renderPanel(series: SeriesRead) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <VoiceDesignPanel
        series={series}
        character={ada}
        activeJobs={[]}
        isDisabled={false}
        onChanged={() => {}}
      />
    </QueryClientProvider>,
  );
}

const geminiSeries = makeSeries({ tts_provider: "gemini", voice_name: "Kore", characters: [ada] });

describe("VoiceDesignPanel", () => {
  it("lists candidates with their sample and uses or discards them", async () => {
    const api = mockApi({
      "GET /voice-design": () => STATUS,
      "GET /characters/ada/voice/candidates": () => ({
        candidates: [candidate("c1", "A bright voice."), candidate("c2", "A deep voice.")],
        max_open: 3,
      }),
      "POST /characters/ada/voice/candidates/c1/use": () => ({
        character: { ...ada, voice_name: "voice_c1" },
        invalidations: [],
      }),
      "POST /characters/ada/voice/candidates/c2/discard": () => undefined,
      [`GET /series/${geminiSeries.id}`]: () => geminiSeries,
      "GET /series": () => ({ series: [] }),
      "GET /projects": () => ({ projects: [] }),
    });
    renderPanel(geminiSeries);

    const first = await screen.findByRole("listitem", { name: "Designed voice 1" });
    expect(within(first).getByText("“A bright voice.”")).toBeInTheDocument();
    expect(within(first).getByLabelText("Sample of designed voice 1")).toHaveAttribute(
      "src",
      "http://api.test/api/v1/characters/ada/voice/candidates/c1/sample",
    );
    expect(
      screen.getByRole("button", { name: "Design a voice (2 of 3 candidates)" }),
    ).toBeEnabled();

    fireEvent.click(within(first).getByRole("button", { name: "Use this voice" }));
    const second = screen.getByRole("listitem", { name: "Designed voice 2" });
    fireEvent.click(within(second).getByRole("button", { name: "Discard" }));

    await vi.waitFor(() => {
      expect(api.callsTo("POST", "/characters/ada/voice/candidates/c1/use")).toHaveLength(1);
      expect(api.callsTo("POST", "/characters/ada/voice/candidates/c2/discard")).toHaveLength(1);
    });
  });

  it("stops designing at three open candidates", async () => {
    mockApi({
      "GET /voice-design": () => STATUS,
      "GET /characters/ada/voice/candidates": () => ({
        candidates: [candidate("c1", "a"), candidate("c2", "b"), candidate("c3", "c")],
        max_open: 3,
      }),
    });
    renderPanel(geminiSeries);

    expect(
      await screen.findByRole("button", { name: "Design a voice (3 of 3 candidates)" }),
    ).toBeDisabled();
    expect(screen.getByText(/3 designed voices are waiting/)).toBeInTheDocument();
  });

  it("sends the description, or null to build one from the character", async () => {
    const api = mockApi({
      "GET /voice-design": () => STATUS,
      "GET /characters/ada/voice/candidates": () => ({ candidates: [], max_open: 3 }),
      "POST /characters/ada/voice/design": () => ({ id: "job-1", status: "queued" }),
    });
    renderPanel(geminiSeries);

    fireEvent.change(await screen.findByLabelText("Voice description"), {
      target: { value: "  A raspy pirate.  " },
    });
    fireEvent.click(screen.getByRole("button", { name: /Design a voice/ }));

    await vi.waitFor(() =>
      expect(api.callsTo("POST", "/characters/ada/voice/design")[0]?.body).toEqual({
        prompt: "A raspy pirate.",
      }),
    );
  });
});

describe("DesignedVoicesCount", () => {
  it("shows the stored voices against Google's limit", async () => {
    mockApi({ "GET /voice-design": () => STATUS });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DesignedVoicesCount />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Designed voices: 12 / 200")).toBeInTheDocument();
  });
});
