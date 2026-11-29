import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/test/mock-api";

import { SeriesList } from "./series-list";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SeriesList", () => {
  it("shows the series-specific empty state", async () => {
    mockApi({ "GET /series": () => ({ series: [] }) });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SeriesList />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: "Create your first series" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Build a shared world for characters and episodes."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New series" })).toHaveAttribute(
      "href",
      "/app/series/new",
    );
  });
});
