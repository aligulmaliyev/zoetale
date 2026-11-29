import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "@/components/ui/toast";
import type { CouponRead } from "@/lib/admin-ops";

import { CouponsPage } from "./coupons-page";

const BASE = "http://api.test/api/v1";

const FOUNDING: CouponRead = {
  id: "c1",
  code: "FOUNDING30",
  percent_off: 30,
  amount_off_usd: null,
  plan_codes: ["creator", "pro"],
  intervals: ["month"],
  applies_to_packs: false,
  max_uses: null,
  uses: 1,
  expires_at: null,
  is_active: true,
  provider_discount_ids: { paddle: "dsc_founding" },
  note: "",
  created_at: "2026-11-25T10:00:00Z",
};

function stubApi(coupons: CouponRead[]) {
  const posted: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const path = String(input).slice(BASE.length);
      const method = init?.method ?? "GET";
      const json = (value: unknown, status = 200) =>
        new Response(JSON.stringify(value), {
          status,
          headers: { "Content-Type": "application/json" },
        });
      if (method === "GET" && path === "/admin/coupons") return json(coupons);
      if (method === "POST" && path === "/admin/coupons") {
        posted.push(JSON.parse(String(init?.body)));
        return json([FOUNDING], 201);
      }
      throw new Error(`Unexpected request: ${method} ${path}`);
    }),
  );
  return posted;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <CouponsPage />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CouponsPage (M52)", () => {
  it("shows a coupon limited to monthly prices", async () => {
    stubApi([FOUNDING]);
    renderPage();

    const row = (await screen.findByText("FOUNDING30")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Monthly prices only")).toBeInTheDocument();
  });

  it("creates the founding coupon for monthly prices only, and needs one interval", async () => {
    const posted = stubApi([]);
    renderPage();
    expect(await screen.findByText("No coupons yet.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Code"), { target: { value: "founding30" } });
    fireEvent.change(screen.getByLabelText("Percent off"), { target: { value: "30" } });
    fireEvent.change(screen.getByLabelText("Plans", { exact: false }), {
      target: { value: "creator, pro" },
    });
    fireEvent.change(screen.getByLabelText("Paddle discount id"), {
      target: { value: "dsc_founding" },
    });
    const create = screen.getByRole("button", { name: "Create coupon" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Monthly prices" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Yearly prices" }));
    expect(create).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Monthly prices" }));
    fireEvent.click(create);

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      code: "FOUNDING30",
      percent_off: 30,
      plan_codes: ["creator", "pro"],
      intervals: ["month"],
      applies_to_packs: false,
      paddle_discount_id: "dsc_founding",
    });
  });
});
