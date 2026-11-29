import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BackendHealth } from "./backend-health";

function renderWithQueryClient() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <BackendHealth />
    </QueryClientProvider>,
  );
}

function mockFetchResponse(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })));
}

describe("BackendHealth", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows ready when backend and ffmpeg are available", async () => {
    mockFetchResponse(200, { status: "ok", is_ffmpeg_available: true });
    renderWithQueryClient();
    expect(await screen.findByText("Backend online · ffmpeg ready")).toBeInTheDocument();
  });

  it("warns when ffmpeg is missing", async () => {
    mockFetchResponse(200, { status: "ok", is_ffmpeg_available: false });
    renderWithQueryClient();
    expect(await screen.findByText("Backend online · ffmpeg missing")).toBeInTheDocument();
  });

  it("shows an error when the backend fails", async () => {
    mockFetchResponse(500, { error: { code: "internal_error", message: "boom", details: {} } });
    renderWithQueryClient();
    expect(await screen.findByText("Backend unreachable")).toBeInTheDocument();
  });
});
