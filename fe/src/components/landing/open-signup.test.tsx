import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { CatalogRead, GiftOfferRead } from "@/lib/api-client";

import { LandingPage } from "./landing-page";
import { SessionHintProvider } from "./session-hint";

const CATALOG: CatalogRead = {
  provider: "fake",
  credit_cost_usd: "0.004",
  credits_per_video_minute: 500,
  plans: [
    {
      id: "free",
      code: "free",
      name: { en: "Free" },
      description: {},
      is_draft: false,
      entitlements: {},
      prices: [],
    },
    {
      id: "starter",
      code: "starter",
      name: { en: "Starter" },
      description: {},
      is_draft: true,
      entitlements: { monthly_credits: 2500 },
      prices: [
        { id: "m", interval: "month", amount_usd: "12.00", currency: "USD", is_available: false },
      ],
    },
  ],
  packs: [],
};

const GIFT: GiftOfferRead = {
  id: "g1",
  name: { en: "Launch gift — first 50 creators" },
  credits: 250,
  max_claims: 50,
  remaining: 13,
};

function renderLanding(isSignupOpen: boolean, gift: GiftOfferRead | null = null) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <SessionHintProvider hasSession={false} isSignupOpen={isSignupOpen} gift={gift}>
        <LandingPage catalog={CATALOG} />
      </SessionHintProvider>
    </QueryClientProvider>,
  );
}

function plan(name: string) {
  return screen.getByRole("heading", { name }).closest("article") as HTMLElement;
}

describe("The landing while sign-up is open (M47)", () => {
  it("says Start free everywhere and hides the request form", () => {
    renderLanding(true, GIFT);

    const starts = screen.getAllByRole("link", { name: /Start free/ });
    expect(starts.length).toBeGreaterThanOrEqual(3);
    for (const link of starts) {
      expect(link).toHaveAttribute("href", "/sign-in");
    }
    expect(screen.queryByRole("link", { name: "Request access" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("What do you want to make?")).not.toBeInTheDocument();
    expect(screen.getAllByText("Open beta").length).toBeGreaterThan(0);
    expect(screen.queryByText("Closed beta")).not.toBeInTheDocument();
  });

  it("starts Free, marks paid plans Available soon, and shows the gift band", () => {
    renderLanding(true, GIFT);

    expect(within(plan("Free")).getByRole("link", { name: "Start free" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    const soon = within(plan("Starter")).getByRole("button", { name: "Available soon" });
    expect(soon).toBeDisabled();
    // The price stays.
    expect(within(plan("Starter")).getByText(/12/)).toBeInTheDocument();
    expect(
      screen.getByText("250 free credits for the first 50 creators — 13 left"),
    ).toBeInTheDocument();
  });

  it("shows no band when the gift has no places left", () => {
    renderLanding(true, { ...GIFT, remaining: 0 });
    expect(screen.queryByText("Launch gift")).not.toBeInTheDocument();
  });
});

describe("The landing while sign-up is closed", () => {
  it("is the closed beta exactly as before", () => {
    renderLanding(false, GIFT);

    expect(screen.queryByRole("link", { name: /Start free/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Request access/ }).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("What do you want to make?")).toBeInTheDocument();
    expect(
      within(plan("Starter")).getByRole("link", { name: "Closed beta — request access" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Launch gift")).not.toBeInTheDocument();
  });
});
