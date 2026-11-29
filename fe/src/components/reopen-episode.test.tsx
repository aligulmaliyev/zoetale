import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PROJECT_ID, makeProject } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { ReopenEpisode } from "./reopen-episode";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ReopenEpisode", () => {
  it("explains reopening before it happens", async () => {
    const episode = makeProject({ format: "cartoon", series_id: "s-1", stage: "completed" });
    const api = mockApi({
      [`POST /projects/${PROJECT_ID}/reopen`]: () => ({
        ...episode,
        stage: "render",
        invalidations: [],
      }),
      [`GET /projects/${PROJECT_ID}`]: () => ({ ...episode, stage: "render" }),
      "GET /projects": () => ({ projects: [] }),
    });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ReopenEpisode project={episode} />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Reopen episode" }));
    const dialog = screen.getByRole("alertdialog", { name: "Reopen this episode?" });
    expect(dialog).toHaveTextContent(/goes back to draft/);
    expect(api.calls).toHaveLength(0);

    fireEvent.click(within(dialog).getByRole("button", { name: "Reopen" }));
    await vi.waitFor(() =>
      expect(api.callsTo("POST", `/projects/${PROJECT_ID}/reopen`)).toHaveLength(1),
    );
  });

  it("shows nothing for an episode in progress", () => {
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <ReopenEpisode project={makeProject({ format: "cartoon", stage: "render" })} />
      </QueryClientProvider>,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
