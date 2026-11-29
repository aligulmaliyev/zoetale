import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BillingMeRead, CatalogRead, CheckoutRead, SubscriptionRead } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";

import { BillingPage } from "./billing-page";
import { CheckoutPage } from "./checkout-page";
import { ToastProvider } from "./ui/toast";

const CATALOG: CatalogRead = {
  provider: "fake",
  credit_cost_usd: "0.004",
  credits_per_video_minute: 250,
  plans: [
    {
      id: "free",
      code: "free",
      name: { en: "Free", az: "Pulsuz" },
      description: {},
      is_draft: false,
      entitlements: {},
      prices: [],
    },
    {
      id: "starter",
      code: "starter",
      name: { en: "Starter", az: "Başlanğıc" },
      description: {},
      is_draft: false,
      entitlements: { monthly_credits: 2500, max_render_resolution: "1080p" },
      prices: [
        {
          id: "starter-m",
          interval: "month",
          amount_usd: "12.00",
          currency: "USD",
          is_available: true,
        },
        {
          id: "starter-y",
          interval: "year",
          amount_usd: "120.00",
          currency: "USD",
          is_available: true,
        },
      ],
    },
  ],
  packs: [
    {
      id: "pack-1",
      code: "small",
      name: { en: "Small" },
      credits: 1000,
      amount_usd: "5.00",
      currency: "USD",
      is_available: true,
    },
  ],
};

const FREE: BillingMeRead = {
  plan_code: "free",
  plan_name: { en: "Free", az: "Pulsuz" },
  entitlements: {},
  subscription: null,
  credits: { monthly: 0, lasting: 1250, held: 0, available: 1250, is_unlimited: false },
  has_portal: false,
};

const SUBSCRIPTION: SubscriptionRead = {
  id: "sub",
  status: "active",
  plan_code: "starter",
  interval: "month",
  amount_usd: "12.00",
  current_period_start: "2026-11-01T00:00:00Z",
  current_period_end: "2026-12-01T00:00:00Z",
  cancel_at_period_end: false,
  scheduled_plan_code: null,
  scheduled_interval: null,
  past_due_since: null,
  grace_ends_at: null,
};

function renderWith(node: React.ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>{node}</ToastProvider>
    </QueryClientProvider>,
  );
}

function billingApi(
  me: BillingMeRead,
  catalog: CatalogRead = CATALOG,
  extra: Parameters<typeof mockApi>[0] = {},
) {
  let current = me;
  return mockApi({
    "GET /billing/catalog": () => catalog,
    "GET /billing/me": () => current,
    "GET /billing/transactions": () => ({ items: [] }),
    "GET /billing/credits": () => ({
      items: [
        {
          id: "e1",
          kind: "grant_once",
          bucket: "lasting",
          delta: 1250,
          job_id: null,
          note: "",
          created_at: "2026-11-20T10:00:00Z",
        },
      ],
    }),
    "POST /billing/checkout": () => ({
      session_id: "cs1",
      kind: "redirect",
      url: "http://localhost/billing/checkout/cs1",
      client_token: null,
      environment: null,
      price_id: null,
      custom_data: {},
    }),
    "POST /billing/subscription/cancel": () => {
      current = {
        ...current,
        subscription: current.subscription && {
          ...current.subscription,
          cancel_at_period_end: true,
        },
      };
      return current;
    },
    ...extra,
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BillingPage", () => {
  it("shows the credits, the plans, and the packs, prices in money and credits with the icon", async () => {
    billingApi(FREE);
    renderWith(<BillingPage />);

    expect(await screen.findByRole("heading", { name: "Free" })).toBeInTheDocument();
    expect(screen.getAllByText("1,250 credits").length).toBeGreaterThan(0);
    expect(screen.getByText("≈ 5 min of video", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("$12")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Yearly/ }));
    expect(screen.getByText("$120")).toBeInTheDocument();
    expect(screen.getByText("$5")).toBeInTheDocument();
    expect(await screen.findByText("Welcome credits")).toBeInTheDocument();
  });

  it("starts a checkout for a plan and for a credit pack", async () => {
    const api = billingApi(FREE);
    renderWith(<BillingPage />);

    fireEvent.click(await screen.findByRole("button", { name: "Choose plan" }));
    await waitFor(() =>
      expect(api.callsTo("POST", "/billing/checkout")[0]?.body).toEqual({
        plan_price_id: "starter-m",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Buy" }));
    await waitFor(() =>
      expect(api.callsTo("POST", "/billing/checkout")[1]?.body).toEqual({
        credit_pack_id: "pack-1",
      }),
    );
  });

  it("cancels a plan after a confirmation and offers to keep it", async () => {
    const api = billingApi({ ...FREE, plan_code: "starter", subscription: SUBSCRIPTION });
    renderWith(<BillingPage />);

    expect(await screen.findByText(/Renews on/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel plan" }));
    const dialog = screen.getByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel plan" }));

    await waitFor(() =>
      expect(api.callsTo("POST", "/billing/subscription/cancel")).toHaveLength(1),
    );
    expect(await screen.findByRole("button", { name: "Keep my plan" })).toBeInTheDocument();
  });

  it("opens Paddle's portal in a tab made during the click (M52)", async () => {
    const tab = { opener: window as unknown, location: { replace: vi.fn() }, close: vi.fn() };
    const open = vi.fn(() => tab);
    vi.stubGlobal("open", open);
    let answerPortal!: (value: { url: string }) => void;
    billingApi(
      { ...FREE, plan_code: "starter", subscription: SUBSCRIPTION, has_portal: true },
      CATALOG,
      {
        "GET /billing/portal": () =>
          new Promise<{ url: string }>((resolve) => {
            answerPortal = resolve;
          }),
      },
    );
    renderWith(<BillingPage />);

    fireEvent.click(await screen.findByRole("button", { name: "Payment method and invoices" }));

    // The tab exists before the request returns (a later one is a blocked pop-up).
    expect(open).toHaveBeenCalledWith("", "_blank");
    expect(tab.opener).toBeNull();
    await waitFor(() => expect(answerPortal).toBeDefined());
    answerPortal({ url: "https://customer-portal.paddle.com/cpl_01" });
    await waitFor(() =>
      expect(tab.location.replace).toHaveBeenCalledWith(
        "https://customer-portal.paddle.com/cpl_01",
      ),
    );
    expect(tab.close).not.toHaveBeenCalled();
  });

  it("names the plan of each payment and opens its invoice through the API (M52)", async () => {
    billingApi({ ...FREE, plan_code: "starter", subscription: SUBSCRIPTION }, CATALOG, {
      "GET /billing/transactions": () => ({
        items: [
          {
            id: "t1",
            kind: "subscription",
            status: "completed",
            amount_usd: "12.00",
            currency: "USD",
            credits: null,
            plan_code: "starter",
            invoice_url: "/billing/transactions/t1/invoice",
            billed_at: "2026-11-25T10:00:00Z",
          },
        ],
      }),
    });
    renderWith(<BillingPage />);

    expect(await screen.findByText("Plan: Starter")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Invoice" })).toHaveAttribute(
      "href",
      "http://api.test/api/v1/billing/transactions/t1/invoice",
    );
  });

  it("shows unlimited credits for an admin and sells nothing", async () => {
    billingApi({
      ...FREE,
      credits: { monthly: 0, lasting: 0, held: 0, available: 0, is_unlimited: true },
    });
    renderWith(<BillingPage />);

    expect(await screen.findByText("Unlimited")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Choose plan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buy" })).not.toBeInTheDocument();
  });
});

describe("BillingPage with payments switched off (M48)", () => {
  it("shows the published prices with Coming soon and no way to buy", async () => {
    const off: CatalogRead = {
      ...CATALOG,
      provider: "off",
      plans: CATALOG.plans.map((plan) => ({
        ...plan,
        prices: plan.prices.map((price) => ({ ...price, is_available: false })),
      })),
      packs: CATALOG.packs.map((pack) => ({ ...pack, is_available: false })),
    };
    const api = billingApi(FREE, off);
    renderWith(<BillingPage />);

    expect(await screen.findByText("$12")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Coming soon" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Choose plan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Buy" })).not.toBeInTheDocument();
    expect(screen.getByText(/paid plans are coming soon/)).toBeInTheDocument();
    expect(api.callsTo("POST", "/billing/checkout")).toHaveLength(0);
  });
});

describe("CheckoutPage", () => {
  const OPEN: CheckoutRead = {
    id: "cs1",
    status: "open",
    plan_code: null,
    plan_name: null,
    interval: null,
    pack_code: "small",
    pack_name: { en: "Small" },
    credits: 1000,
    amount_usd: "5.00",
    currency: "USD",
  };

  it("lets the test provider succeed and shows the result", async () => {
    let checkout = OPEN;
    const api = mockApi({
      "GET /billing/catalog": () => CATALOG,
      "GET /billing/checkout/cs1": () => checkout,
      "POST /billing/fake/sessions/cs1/complete": () => {
        checkout = { ...OPEN, status: "completed" };
        return checkout;
      },
      "GET /billing/me": () => FREE,
    });
    renderWith(<CheckoutPage sessionId="cs1" />);

    fireEvent.click(await screen.findByRole("button", { name: "Pay (succeeds)" }));
    expect(
      await screen.findByText("Payment received. Your credits are ready."),
    ).toBeInTheDocument();
    expect(api.callsTo("POST", "/billing/fake/sessions/cs1/complete")[0]?.body).toEqual({
      outcome: "succeeds",
    });
  });

  it("waits for the webhook with a real provider", async () => {
    mockApi({
      "GET /billing/catalog": () => ({ ...CATALOG, provider: "paddle" }),
      "GET /billing/checkout/cs1": () => OPEN,
    });
    renderWith(<CheckoutPage sessionId="cs1" />);

    expect(await screen.findByText("Waiting for the payment to be confirmed…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pay (succeeds)" })).not.toBeInTheDocument();
  });
});
