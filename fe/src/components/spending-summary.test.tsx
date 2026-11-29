import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as baseRender, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SpendingRead } from "@/lib/api-client";

import { readable } from "@/test/readable-text";

import { SpendingSummary } from "./spending-summary";

function render(node: React.ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  return baseRender(<QueryClientProvider client={queryClient}>{node}</QueryClientProvider>);
}

function spending(overrides: Partial<SpendingRead> = {}): SpendingRead {
  return {
    spent_usd: 1.2,
    reserved_usd: null,
    limit_usd: null,
    remaining_usd: null,
    unknown_price_kinds: [],
    ...overrides,
  };
}

describe("SpendingSummary", () => {
  it("shows what was spent", () => {
    render(<SpendingSummary spending={spending()} />);

    expect(screen.getByText(readable("Spent: 300 credits"))).toBeInTheDocument();
    expect(screen.queryByText(/price unknown/)).not.toBeInTheDocument();
  });

  it("says when a recorded call has no known price", () => {
    render(<SpendingSummary spending={spending({ unknown_price_kinds: ["voice_design"] })} />);

    expect(screen.getByText(readable("Spent: 300 credits"))).toBeInTheDocument();
    expect(screen.getByText("(+ Voice Design, price unknown)")).toBeInTheDocument();
  });

  it("shows the limit, what is left, and what queued work reserves", () => {
    render(
      <SpendingSummary
        spending={spending({ limit_usd: 5, remaining_usd: 3.2, reserved_usd: 0.6 })}
      />,
    );

    expect(screen.getByText(readable("Spent: 300 credits / 1,250 credits"))).toBeInTheDocument();
    expect(
      screen.getByText(readable(/800 credits left · 150 credits reserved by queued work/)),
    ).toBeInTheDocument();
  });
});
