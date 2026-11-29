import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { BillingMeRead, MeRead } from "@/lib/api-client";
import { ApiError } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { AccountPage } from "./account-page";
import { ErrorAlert } from "./ui/alert";
import { ToastProvider } from "./ui/toast";

const ME: MeRead = {
  id: "u1",
  email: "ada@example.com",
  display_name: "Ada",
  avatar_url: null,
  role: "user",
  is_age_confirmed: true,
  has_api_key: false,
  has_acknowledged_gemini_terms: false,
};

const BILLING: BillingMeRead = {
  plan_code: "free",
  plan_name: { en: "Free", az: "Pulsuz" },
  entitlements: {},
  subscription: null,
  credits: { monthly: 0, lasting: 1250, held: 0, available: 1250, is_unlimited: false },
  has_portal: false,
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

function account() {
  let samples = 3_000_000;
  const api = mockApi({
    "GET /auth/me": () => ME,
    "GET /billing/me": () => BILLING,
    "DELETE /account": () => undefined,
    "GET /account/storage": () => ({
      used_bytes: 2_147_483_648,
      limit_bytes: 10_737_418_240,
      reconciled_at: "2026-11-20T09:00:00Z",
      is_stale: false,
    }),
    "GET /account/voice-samples": () => ({ bytes: samples }),
    "DELETE /account/voice-samples": () => {
      samples = 0;
      return undefined;
    },
  });
  return api;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AccountPage", () => {
  it("shows the plan and the credits, with the way to Plan & billing", async () => {
    account();
    renderWith(<AccountPage />);

    expect(await screen.findByText("Free")).toBeInTheDocument();
    expect(screen.getByText("1,250 credits")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Manage plan" })).toHaveAttribute(
      "href",
      "/app/billing",
    );
    expect(screen.queryByText(/Gemini/)).not.toBeInTheDocument();
  });

  it("deletes the account only after the email is typed and confirmed", async () => {
    const api = account();
    renderWith(<AccountPage />);

    const submit = await screen.findByRole("button", { name: "Delete my account" });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Type your email address to confirm"), {
      target: { value: "Ada@Example.com" },
    });
    fireEvent.click(submit);
    fireEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete everything" }),
    );

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith("/sign-in"));
    expect(api.callsTo("DELETE", "/account")[0]?.body).toEqual({
      confirm_email: "Ada@Example.com",
    });
  });

  it("shows the storage used against the quota", async () => {
    account();
    renderWith(<AccountPage />);

    expect(await screen.findByRole("meter", { name: "Storage used" })).toHaveAttribute(
      "aria-valuenow",
      "20",
    );
    expect(screen.getByText("2.0 GB of 10 GB used")).toBeInTheDocument();
    expect(screen.getByText("Used: 20%")).toBeInTheDocument();
  });

  it("deletes the stored voice samples after a confirmation", async () => {
    const api = account();
    renderWith(<AccountPage />);

    expect(screen.getByRole("link", { name: "Free up space" })).toHaveAttribute(
      "href",
      "/app/account/storage",
    );
    fireEvent.click(await screen.findByRole("button", { name: /Delete voice samples/ }));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(api.callsTo("DELETE", "/account/voice-samples")).toHaveLength(1));
    expect(await screen.findByText("No voice samples are stored.")).toBeInTheDocument();
  });
});

describe("Not enough credits", () => {
  it("links an insufficient-credits error to Plan & billing", () => {
    render(
      <ErrorAlert
        error={
          new ApiError(409, "insufficient_credits", "Not enough credits.", {
            needed: 120,
            available: 30,
          })
        }
      />,
    );

    expect(screen.getByText("Not enough credits")).toBeInTheDocument();
    expect(screen.getByText("This needs 120 credits; 30 are available.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Plan & billing" })).toHaveAttribute(
      "href",
      "/app/billing",
    );
  });
});
