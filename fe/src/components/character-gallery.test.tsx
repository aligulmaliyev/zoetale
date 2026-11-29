import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeCharacter, makeSeries, SERIES_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { CharacterGallery } from "./character-gallery";

afterEach(() => {
  vi.unstubAllGlobals();
  mockRouter.push.mockReset();
});

const DRAFT = {
  name: "Qara Quzu",
  personality: "Utancaqdır.",
  visual_description: "A small black lamb with a red scarf.",
  voice_style: "soft, shy",
};

function routes(draftJob: Record<string, unknown>) {
  return {
    [`GET /series/${SERIES_ID}`]: () => makeSeries({ characters: [] }),
    [`GET /voice-replacements?series_id=${SERIES_ID}`]: () => ({ replacements: [] }),
    [`POST /series/${SERIES_ID}/characters/draft`]: () => ({ id: "job-draft", status: "queued" }),
    "GET /jobs/job-draft": () => ({ id: "job-draft", ...draftJob }),
    [`POST /series/${SERIES_ID}/characters`]: () =>
      makeCharacter({ id: "quzu", name: "Qara Quzu" }),
  };
}

function renderGallery() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <CharacterGallery seriesId={SERIES_ID} />
    </QueryClientProvider>,
  );
}

async function openForm() {
  // The header and the empty state both offer it.
  const [add] = await screen.findAllByRole("button", { name: "Add character" });
  fireEvent.click(add);
}

describe("Add character from a name", () => {
  it("fills the form from the draft, and the edited form is saved", async () => {
    const api = mockApi(
      routes({ status: "succeeded", error_message: null, character_draft: DRAFT }),
    );
    renderGallery();
    await openForm();

    fireEvent.change(screen.getByRole("textbox", { name: "Start from a name" }), {
      target: { value: " qara quzu " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Fill in" }));

    expect(await screen.findByText(/Filled in from the name/)).toBeInTheDocument();
    expect(api.callsTo("POST", `/series/${SERIES_ID}/characters/draft`)[0]?.body).toEqual({
      phrase: "qara quzu",
    });
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Qara Quzu");
    expect(screen.getByRole("textbox", { name: "Look" })).toHaveValue(DRAFT.visual_description);
    expect(screen.getByRole("textbox", { name: "Voice style" })).toHaveValue("soft, shy");
    fireEvent.change(screen.getByRole("textbox", { name: "Personality" }), {
      target: { value: "Edited." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add character" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `/series/${SERIES_ID}/characters`)[0]?.body).toEqual({
        name: "Qara Quzu",
        visual_description: DRAFT.visual_description,
        personality: "Edited.",
        voice_style: "soft, shy",
      }),
    );
    expect(mockRouter.push).toHaveBeenCalledWith(`/app/series/${SERIES_ID}/characters/quzu`);
  });

  it("asks for a phrase before drafting", async () => {
    const api = mockApi(routes({ status: "succeeded", character_draft: DRAFT }));
    renderGallery();
    await openForm();

    fireEvent.click(screen.getByRole("button", { name: "Fill in" }));

    expect(screen.getByText("Type a name or a short phrase first.")).toBeInTheDocument();
    expect(api.callsTo("POST", `/series/${SERIES_ID}/characters/draft`)).toHaveLength(0);
  });

  it("shows why a draft failed and keeps the form empty", async () => {
    mockApi(routes({ status: "failed", error_message: "Gemini is down." }));
    renderGallery();
    await openForm();

    fireEvent.change(screen.getByRole("textbox", { name: "Start from a name" }), {
      target: { value: "quzu" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Fill in" }));

    expect(await screen.findByText("Gemini is down.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("");
  });
});
