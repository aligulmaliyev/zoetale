import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/test/mock-api";

import { RequestAccessForm } from "./request-access-form";

function renderForm() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <RequestAccessForm />
    </QueryClientProvider>,
  );
}

function fillIn() {
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: " Ada " } });
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ada@example.com" } });
  fireEvent.change(screen.getByLabelText("What do you want to make?"), {
    target: { value: "A series for children" },
  });
}

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RequestAccessForm", () => {
  it("sends the request with the empty honeypot and the locale, then thanks", async () => {
    const api = mockApi({
      "POST /public/waitlist": () => json(202, { status: "accepted" }),
    });
    renderForm();
    fillIn();
    fireEvent.click(screen.getByRole("button", { name: "Request access" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Thanks. We read every request and will email you when there is a place.",
    );
    expect(api.callsTo("POST", "/public/waitlist")[0].body).toEqual({
      name: "Ada",
      email: "ada@example.com",
      wants: "A series for children",
      company: "",
      website: "",
      locale: "en",
      utm_source: "",
      utm_medium: "",
      utm_campaign: "",
      referrer: "",
    });
  });

  it("checks the fields before sending anything", () => {
    const api = mockApi({});
    renderForm();
    fireEvent.click(screen.getByRole("button", { name: "Request access" }));

    expect(screen.getByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(api.calls).toHaveLength(0);
  });

  it("says when there were too many requests", async () => {
    mockApi({
      "POST /public/waitlist": () =>
        json(429, { error: { code: "rate_limited", message: "Too many.", details: {} } }),
    });
    renderForm();
    fillIn();
    fireEvent.click(screen.getByRole("button", { name: "Request access" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Too many requests/);
  });

  it("shows the fields the server refused", async () => {
    mockApi({
      "POST /public/waitlist": () =>
        json(422, {
          error: {
            code: "validation_error",
            message: "Invalid request.",
            details: { errors: [{ loc: ["body", "email"], msg: "bad", type: "value_error" }] },
          },
        }),
    });
    renderForm();
    fillIn();
    fireEvent.click(screen.getByRole("button", { name: "Request access" }));

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
