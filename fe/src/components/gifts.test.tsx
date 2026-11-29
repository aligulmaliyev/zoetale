import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { claimGift, type CatalogRead, type GiftOfferRead } from "@/lib/api-client";
import { GIFT_LATER_KEY } from "@/lib/gifts";
import { mockApi } from "@/test/mock-api";
import { mockLocation, mockRouter } from "@/test/router";

import { InsufficientCreditsDialog } from "./credits-chip";
import { GiftOffer } from "./gifts";

const GIFT: GiftOfferRead = {
  id: "g1",
  name: { en: "Launch gift — first 50 creators", az: "Start hədiyyəsi — ilk 50 yaradıcı" },
  credits: 250,
  max_claims: 50,
  remaining: 13,
};

const CATALOG: CatalogRead = {
  provider: "fake",
  credit_cost_usd: "0.004",
  credits_per_video_minute: 50,
  plans: [],
  packs: [],
};

function renderWith(node: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={queryClient}>{node}</QueryClientProvider>);
}

function errorResponse(status: number, code: string, details: Record<string, unknown> = {}) {
  return new Response(JSON.stringify({ error: { code, message: "Refused.", details } }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function giftApi(routes: Record<string, () => unknown> = {}) {
  return mockApi({
    "GET /gifts/available": () => ({ gift: GIFT }),
    "GET /billing/catalog": () => CATALOG,
    "GET /billing/me": () => ({}),
    ...routes,
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  document.cookie = "csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("GiftOffer", () => {
  it("offers the gift and adds its credits on Accept", async () => {
    let isClaimed = false;
    const api = giftApi({
      // Once claimed, the server offers no gift: the pop-up must still show the result.
      "GET /gifts/available": () => ({ gift: isClaimed ? null : GIFT }),
      "POST /gifts/claim": () => {
        isClaimed = true;
        return { credits: 250, gift: { ...GIFT, remaining: 12 } };
      },
    });
    renderWith(<GiftOffer />);

    expect(await screen.findByRole("dialog", { name: "A gift for you" })).toBeInTheDocument();
    expect(
      screen.getByText("You are one of the first 50 creators: 13 gifts left."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Accept" }));

    expect(await screen.findByRole("dialog", { name: "Credits added" })).toBeInTheDocument();
    expect(await screen.findByText("That is about 5 min of finished video.")).toBeInTheDocument();
    expect(api.callsTo("POST", "/gifts/claim")[0]?.body).toEqual({ gift_id: "g1" });
    await waitFor(() => expect(api.callsTo("GET", "/gifts/available").length).toBeGreaterThan(1));
    expect(screen.getByRole("dialog", { name: "Credits added" })).toBeInTheDocument();
  });

  it("says what a gift under a minute buys in seconds", async () => {
    giftApi({
      "GET /billing/catalog": () => ({ ...CATALOG, credits_per_video_minute: 500 }),
      "POST /gifts/claim": () => ({ credits: 250, gift: GIFT }),
    });
    renderWith(<GiftOffer />);
    fireEvent.click(await screen.findByRole("button", { name: "Accept" }));
    expect(await screen.findByText("That is about 30 s of finished video.")).toBeInTheDocument();
  });

  it("says kindly when the last place went before Accept", async () => {
    giftApi({
      "POST /gifts/claim": () =>
        errorResponse(409, "gift_unavailable", { reason: "gift_all_taken" }),
    });
    renderWith(<GiftOffer />);

    fireEvent.click(await screen.findByRole("button", { name: "Accept" }));

    expect(
      await screen.findByRole("dialog", { name: "All gifts have been taken" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("holds the gift back after Later until the next sign-in", async () => {
    document.cookie = "csrf=first-session";
    giftApi();
    const first = renderWith(<GiftOffer />);
    fireEvent.click(await screen.findByRole("button", { name: "Later" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(window.localStorage.getItem(GIFT_LATER_KEY)).toMatch(/^g1:/);
    first.unmount();

    // The same session: still held back.
    const again = renderWith(<GiftOffer />);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    again.unmount();

    // A new sign-in has a new CSRF token: offered again.
    document.cookie = "csrf=second-session";
    renderWith(<GiftOffer />);
    expect(await screen.findByRole("dialog", { name: "A gift for you" })).toBeInTheDocument();
  });

  it("shows nothing when no gift is offered", async () => {
    const api = giftApi({ "GET /gifts/available": () => ({ gift: null }) });
    renderWith(<GiftOffer />);
    await waitFor(() => expect(api.callsTo("GET", "/gifts/available")).toHaveLength(1));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("Redeeming a gift code", () => {
  it("opens with the code from ?gift= and clears the link when closed", async () => {
    mockLocation.pathname = "/app";
    mockLocation.search = "gift=friends-25&tab=1";
    const api = giftApi({ "POST /gifts/redeem": () => ({ credits: 25, gift: GIFT }) });
    renderWith(<GiftOffer />);

    expect(screen.getByRole("dialog", { name: "Redeem a gift code" })).toBeInTheDocument();
    expect(screen.getByLabelText("Gift code")).toHaveValue("FRIENDS-25");
    fireEvent.click(screen.getByRole("button", { name: "Redeem" }));
    expect(await screen.findByRole("dialog", { name: "Credits added" })).toBeInTheDocument();
    expect(api.callsTo("POST", "/gifts/redeem")[0]?.body).toEqual({ code: "FRIENDS-25" });
    // The pop-up's offer is not asked for while a link's code is open.
    expect(api.callsTo("GET", "/gifts/available")).toHaveLength(0);

    // The dialog's own × and the Close button both close it.
    fireEvent.click(screen.getAllByRole("button", { name: "Close" })[0]!);
    expect(mockRouter.replace).toHaveBeenCalledWith("/app?tab=1");
  });

  it.each([
    [422, "gift_invalid", {}, "Unknown gift code"],
    [409, "gift_unavailable", { reason: "gift_expired" }, "This gift is not open"],
    [409, "gift_unavailable", { reason: "gift_paused" }, "This gift is not open"],
    [409, "gift_unavailable", { reason: "gift_already_claimed" }, "Already used"],
    [409, "gift_unavailable", { reason: "gift_all_taken" }, "All gifts have been taken"],
  ])("explains %s %s %o", async (status, code, details, title) => {
    mockLocation.search = "gift=NOPE";
    giftApi({ "POST /gifts/redeem": () => errorResponse(status, code, details) });
    renderWith(<GiftOffer />);

    fireEvent.click(screen.getByRole("button", { name: "Redeem" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(title);
  });
});

describe("InsufficientCreditsDialog without Paddle", () => {
  const NOT_ENOUGH = () => errorResponse(409, "insufficient_credits", { needed: 28, available: 0 });

  /** Any request answered `409 insufficient_credits` opens the dialog. */
  async function runOutOfCredits() {
    await act(async () => {
      await claimGift("x").catch(() => undefined);
    });
  }

  it("offers a gift code and no checkout while nothing can be bought", async () => {
    giftApi({ "POST /gifts/claim": NOT_ENOUGH });
    renderWith(<InsufficientCreditsDialog />);
    await runOutOfCredits();

    expect(await screen.findByRole("dialog", { name: "Not enough credits" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Paid plans are coming soon")).toBeInTheDocument());
    expect(screen.queryByRole("link", { name: "Buy credits" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Redeem a gift code" }));
    expect(screen.getByRole("dialog", { name: "Redeem a gift code" })).toBeInTheDocument();
  });

  it("keeps buying with Paddle and a published catalog", async () => {
    giftApi({
      "GET /billing/catalog": () => ({ ...CATALOG, provider: "paddle" }),
      "POST /gifts/claim": NOT_ENOUGH,
    });
    renderWith(<InsufficientCreditsDialog />);
    await runOutOfCredits();

    expect(await screen.findByRole("link", { name: "Buy credits" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Redeem a gift code" })).toBeInTheDocument();
  });
});
