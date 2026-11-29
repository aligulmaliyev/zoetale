import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "@/components/ui/toast";
import { en } from "@/i18n/messages/en";
import type { GiftRead } from "@/lib/admin-ops";

import { GiftsPage, giftWindow } from "./gifts-page";

const BASE = "http://api.test/api/v1";

const LAUNCH: GiftRead = {
  id: "g1",
  name: { en: "Launch gift", az: "Start hədiyyəsi" },
  credits: 250,
  kind: "first_n",
  max_claims: 50,
  code: null,
  starts_at: null,
  ends_at: null,
  is_active: true,
  claims_count: 37,
  remaining: 13,
  total_credits: 9250,
  note: "",
  is_auto_grant_existing: false,
  live_since: "2026-11-21T10:00:00Z",
  automatic_claims_count: 0,
  created_at: "2026-11-21T10:00:00Z",
};

interface Call {
  method: string;
  path: string;
  body: unknown;
}

function stubApi(gifts: GiftRead[]) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const path = String(input).slice(BASE.length);
      const method = init?.method ?? "GET";
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null;
      calls.push({ method, path, body });
      const json = (value: unknown, status = 200) =>
        new Response(JSON.stringify(value), {
          status,
          headers: { "Content-Type": "application/json" },
        });
      if (method === "GET" && path === "/admin/gifts") return json(gifts);
      if (method === "GET" && path === "/admin/gifts/g1/claims") {
        return json([
          {
            id: "c1",
            user_id: "u1",
            email: "ayla@example.com",
            claimed_at: "2026-11-21T11:00:00Z",
          },
          { id: "c2", user_id: null, email: null, claimed_at: "2026-11-21T12:00:00Z" },
        ]);
      }
      if (method === "PATCH" || method === "POST")
        return json(LAUNCH, method === "POST" ? 201 : 200);
      throw new Error(`Unexpected request: ${method} ${path}`);
    }),
  );
  return calls;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <GiftsPage />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("GiftsPage", () => {
  it("lists a gift with its claims, credits given, claims, and CSV", async () => {
    stubApi([LAUNCH]);
    renderPage();

    const row = (await screen.findByText("Launch gift")).closest("tr") as HTMLElement;
    expect(within(row).getByText(/37 \/ 50/)).toBeInTheDocument();
    expect(within(row).getByRole("progressbar", { name: "Claimed" })).toHaveAttribute(
      "aria-valuenow",
      "37",
    );
    expect(within(row).getByText("9250")).toBeInTheDocument();
    expect(within(row).getByText("Active")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Download CSV" })).toHaveAttribute(
      "href",
      `${BASE}/admin/gifts/g1/claims.csv`,
    );

    fireEvent.click(within(row).getByRole("button", { name: "Claims" }));
    expect(await screen.findByText("ayla@example.com")).toBeInTheDocument();
    expect(screen.getByText("Deleted account")).toBeInTheDocument();
  });

  it("pauses a gift", async () => {
    const calls = stubApi([LAUNCH]);
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Pause" }));
    await waitFor(() =>
      expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({ is_active: false }),
    );
  });

  it("locks credits, kind, and code once claimed, and sends only what may change", async () => {
    const calls = stubApi([LAUNCH]);
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    expect(screen.getAllByLabelText("Credits").at(-1)).toBeDisabled();
    expect(screen.getAllByLabelText("Kind").at(-1)).toBeDisabled();
    expect(screen.getByText(en.ops.gifts.lockedHint)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(calls.some((call) => call.method === "PATCH")).toBe(true));
    const body = calls.find((call) => call.method === "PATCH")?.body as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual(
      ["ends_at", "is_active", "max_claims", "name", "note", "starts_at"].sort(),
    );
  });

  it("creates a code gift with both names", async () => {
    const calls = stubApi([]);
    renderPage();
    expect(await screen.findByText("No gifts yet.")).toBeInTheDocument();

    const create = screen.getByRole("button", { name: "Create gift" });
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Name (English)"), { target: { value: "Friends" } });
    fireEvent.change(screen.getByLabelText("Name (Azerbaijani)"), { target: { value: "Dostlar" } });
    fireEvent.change(screen.getByLabelText("Credits"), { target: { value: "25" } });
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "code" } });
    fireEvent.change(screen.getByLabelText("Code"), { target: { value: "friends-25" } });
    fireEvent.click(create);

    await waitFor(() => expect(calls.some((call) => call.method === "POST")).toBe(true));
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({
      name: { en: "Friends", az: "Dostlar" },
      credits: 25,
      kind: "code",
      code: "FRIENDS-25",
      max_claims: null,
      starts_at: null,
      ends_at: null,
      is_active: false,
      note: "",
    });
  });
});

describe("giftWindow", () => {
  it("says when a gift is open", () => {
    expect(giftWindow(LAUNCH, "en", en)).toBe("Always");
    expect(giftWindow({ ...LAUNCH, ends_at: "2026-12-31T12:00:00Z" }, "en", en)).toMatch(/^Until /);
    expect(giftWindow({ ...LAUNCH, starts_at: "2026-12-01T12:00:00Z" }, "en", en)).toMatch(
      /^From /,
    );
    expect(
      giftWindow(
        { ...LAUNCH, starts_at: "2026-12-01T12:00:00Z", ends_at: "2026-12-31T12:00:00Z" },
        "en",
        en,
      ),
    ).toContain(" – ");
  });
});
