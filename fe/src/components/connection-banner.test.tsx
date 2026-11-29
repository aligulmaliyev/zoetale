import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConnectionBanner } from "@/components/connection-banner";

const LOST = "Connection lost. Reconnecting…";
const OFFLINE = "You're offline. We'll reconnect when the connection is back.";
const BACK = "Back online";

function Consumer({ queryFn }: { queryFn: () => Promise<string> }) {
  useQuery({ queryKey: ["data"], queryFn, retry: false });
  return null;
}

function renderBanner(queryFn: () => Promise<string>) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ConnectionBanner />
      <Consumer queryFn={queryFn} />
    </QueryClientProvider>,
  );
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("ConnectionBanner", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows nothing while requests succeed", async () => {
    renderBanner(() => Promise.resolve("ok"));
    await advance(5000);
    expect(screen.queryByText(LOST)).not.toBeInTheDocument();
  });

  it("waits 3 s, retries /health with backoff, then says it is back", async () => {
    const health = vi.fn().mockRejectedValueOnce(new TypeError("Failed to fetch"));
    health.mockResolvedValue(
      new Response(JSON.stringify({ status: "ok", is_ffmpeg_available: true }), { status: 200 }),
    );
    vi.stubGlobal("fetch", health);
    const data = vi.fn().mockRejectedValueOnce(new TypeError("Failed to fetch"));
    data.mockResolvedValue("ok");
    renderBanner(data);

    await advance(1000);
    expect(screen.queryByText(LOST)).not.toBeInTheDocument();
    await advance(2100);
    expect(screen.getByText(LOST)).toBeInTheDocument();
    // The first /health check (after 2 s) fails, the next (4 s later) succeeds.
    await advance(4100);
    expect(health).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(LOST)).not.toBeInTheDocument();
    expect(screen.getByText(BACK)).toBeInTheDocument();
    // What failed while the server was away loads again at once.
    expect(data).toHaveBeenCalledTimes(2);
    await advance(2100);
    expect(screen.queryByText(BACK)).not.toBeInTheDocument();
  });

  it("does not treat an API error answer as the server being down", async () => {
    renderBanner(() => Promise.reject(new Error("Scene not found")));
    await advance(5000);
    expect(screen.queryByText(LOST)).not.toBeInTheDocument();
  });

  it("never flashes for a short offline blip", async () => {
    const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    renderBanner(() => Promise.resolve("ok"));
    onLine.mockReturnValue(false);
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    await advance(1000);
    onLine.mockReturnValue(true);
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    await advance(5000);
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
    expect(screen.queryByText(BACK)).not.toBeInTheDocument();
  });

  it("shows when the browser stays offline, and when it is back", async () => {
    const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    renderBanner(() => Promise.resolve("ok"));
    onLine.mockReturnValue(false);
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    await advance(3100);
    expect(screen.getByText(OFFLINE)).toBeInTheDocument();
    onLine.mockReturnValue(true);
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument();
    expect(screen.getByText(BACK)).toBeInTheDocument();
  });
});
