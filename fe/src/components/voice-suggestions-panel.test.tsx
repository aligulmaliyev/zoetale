import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CharacterChangeRead, JobRead, VoiceSuggestionRead } from "@/lib/api-client";
import { makeCharacter, makeSeries } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { VoiceSuggestionsPanel } from "./voice-suggestions-panel";

afterEach(() => {
  vi.unstubAllGlobals();
});

const ada = makeCharacter({ id: "ada", name: "Ada", voice_name: "Achernar" });
const series = makeSeries({ characters: [ada] });

function status(isAvailable: boolean) {
  return {
    is_available: isAvailable,
    unavailable_reason: isAvailable ? null : "GEMINI_API_KEY is not set.",
    stored_count: 0,
    max_stored_voices: 200,
    max_candidates_per_character: 3,
    candidate_max_age_days: 7,
  };
}

function suggestion(rank: number, voice: string): VoiceSuggestionRead {
  return {
    id: `s${rank}`,
    character_id: "ada",
    voice_name: voice,
    rank,
    reason: `${voice} fits Ada.`,
    sample_text: "Salam, mən Adayam!",
    sample_url: `/characters/ada/voice/suggestions/s${rank}/sample`,
    created_at: "2026-09-30T10:00:00Z",
  };
}

function renderPanel({
  activeJobs = [],
  onChanged = () => {},
}: { activeJobs?: JobRead[]; onChanged?: (result: CharacterChangeRead) => void } = {}) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <VoiceSuggestionsPanel
        series={series}
        character={ada}
        activeJobs={activeJobs}
        isDisabled={false}
        onChanged={onChanged}
      />
    </QueryClientProvider>,
  );
}

describe("VoiceSuggestionsPanel", () => {
  it("lists each suggestion with its reason, line, and sample, and uses one", async () => {
    const onChanged = vi.fn();
    const api = mockApi({
      "GET /voice-design": () => status(true),
      "GET /characters/ada/voice/suggestions": () => ({
        suggestions: [suggestion(1, "Achernar"), suggestion(2, "Leda")],
      }),
      "POST /characters/ada/voice/suggestions/s2/use": () => ({
        character: { ...ada, voice_name: "Leda" },
        invalidations: [],
      }),
      [`GET /series/${series.id}`]: () => series,
      "GET /series": () => ({ series: [] }),
      "GET /projects": () => ({ projects: [] }),
    });
    renderPanel({ onChanged });

    const first = await screen.findByRole("listitem", { name: "Suggestion 1: Achernar" });
    expect(within(first).getByText("Current voice")).toBeInTheDocument();
    expect(within(first).getByText("Achernar fits Ada.")).toBeInTheDocument();
    expect(within(first).getByText("“Salam, mən Adayam!”")).toBeInTheDocument();
    const second = screen.getByRole("listitem", { name: "Suggestion 2: Leda" });
    expect(within(second).getByLabelText("Sample of Leda")).toHaveAttribute(
      "src",
      "http://api.test/api/v1/characters/ada/voice/suggestions/s2/sample",
    );
    expect(screen.getByRole("button", { name: "Suggest again" })).toBeEnabled();

    fireEvent.click(within(second).getByRole("button", { name: "Use this voice" }));

    await vi.waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    expect(api.callsTo("POST", "/characters/ada/voice/suggestions/s2/use")).toHaveLength(1);
  });

  it("asks for suggestions without a designed voice by default", async () => {
    const api = mockApi({
      "GET /voice-design": () => status(true),
      "GET /characters/ada/voice/suggestions": () => ({ suggestions: [] }),
      "POST /characters/ada/voice/suggest": () => ({ id: "job-1", status: "queued" }),
    });
    renderPanel();

    const checkbox = await screen.findByRole("checkbox", {
      name: "Also design a new voice (Voice Design, paid)",
    });
    await vi.waitFor(() => expect(checkbox).toBeEnabled());
    expect(checkbox).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Suggest voices" }));
    await vi.waitFor(() =>
      expect(api.callsTo("POST", "/characters/ada/voice/suggest")[0]?.body).toEqual({
        include_designed_voice: false,
      }),
    );

    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: "Suggest voices" }));
    await vi.waitFor(() =>
      expect(api.callsTo("POST", "/characters/ada/voice/suggest")[1]?.body).toEqual({
        include_designed_voice: true,
      }),
    );
  });

  it("disables the designed voice when Voice Design is unavailable", async () => {
    mockApi({
      "GET /voice-design": () => status(false),
      "GET /characters/ada/voice/suggestions": () => ({ suggestions: [] }),
    });
    renderPanel();

    expect(
      await screen.findByText("Voice Design is not available: GEMINI_API_KEY is not set."),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox")).toBeDisabled();
  });

  it("shows progress while the suggestions are being made", async () => {
    mockApi({
      "GET /voice-design": () => status(true),
      "GET /characters/ada/voice/suggestions": () => ({ suggestions: [] }),
    });
    renderPanel({
      activeJobs: [{ id: "job-1", job_type: "suggest_voices", target_id: "ada" } as JobRead],
    });

    expect(await screen.findByRole("status")).toHaveTextContent("Suggesting voices…");
    expect(screen.getByRole("button", { name: "Suggesting voices…" })).toBeDisabled();
  });
});

describe("VoiceSuggestionsPanel: ElevenLabs (M28)", () => {
  it("shows each suggested voice by its name, not its ID", async () => {
    const elevenSeries = makeSeries({
      characters: [ada],
      tts_provider: "elevenlabs",
      language: "az-AZ",
    });
    mockApi({
      "GET /voice-design": () => status(true),
      "GET /characters/ada/voice/suggestions": () => ({
        suggestions: [suggestion(1, "IKne3meq5aSn9XLyUdCD")],
      }),
      "GET /voices?provider=elevenlabs&language=az-AZ": () => ({
        voices: [
          {
            short_name: "IKne3meq5aSn9XLyUdCD",
            locale: "",
            gender: "male",
            friendly_name: "Charlie",
            description: "deep, confident",
            sample_url: null,
          },
        ],
      }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <VoiceSuggestionsPanel
          series={elevenSeries}
          character={ada}
          activeJobs={[]}
          isDisabled={false}
          onChanged={() => {}}
        />
      </QueryClientProvider>,
    );

    const item = await screen.findByRole("listitem", { name: "Suggestion 1: Charlie" });
    expect(within(item).getByText("1. Charlie")).toBeInTheDocument();
    expect(within(item).queryByText("1. IKne3meq5aSn9XLyUdCD")).not.toBeInTheDocument();
    expect(within(item).getByLabelText("Sample of Charlie")).toBeInTheDocument();
  });
});
