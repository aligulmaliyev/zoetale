import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { listProjects, readCsrfToken, type MeRead } from "@/lib/api-client";
import { mockApi } from "@/test/mock-api";
import { mockLocation, mockRouter } from "@/test/router";

import { AuthGate, redirectFor } from "./auth-gate";
import { LandingPage } from "./landing/landing-page";
import { SessionHintProvider } from "./landing/session-hint";
import { ConfirmAgePage, SignInPage, safeNextPath } from "./sign-in-page";

const ME: MeRead = {
  id: "u1",
  email: "ada@example.com",
  display_name: "Ada",
  avatar_url: null,
  role: "user",
  is_age_confirmed: true,
  has_api_key: true,
  has_acknowledged_gemini_terms: true,
};

function unauthorized() {
  return new Response(
    JSON.stringify({
      error: { code: "not_signed_in", message: "Sign in to continue.", details: {} },
    }),
    { status: 401, headers: { "Content-Type": "application/json" } },
  );
}

function renderWith(node: React.ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={queryClient}>{node}</QueryClientProvider>);
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("AuthGate", () => {
  it("shows the landing page at the root, never guarded (M46)", async () => {
    mockLocation.pathname = "/";
    mockApi({ "GET /auth/me": unauthorized });
    renderWith(
      <SessionHintProvider hasSession={false}>
        <LandingPage catalog={null} />
      </SessionHintProvider>,
    );

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Stories that come alive.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in");
    const accessLinks = screen.getAllByRole("link", { name: /Request access/ });
    expect(accessLinks.length).toBeGreaterThan(0);
    for (const link of accessLinks) {
      expect(link).toHaveAttribute("href", "#request-access");
    }
    for (const link of screen.getAllByRole("link", { name: "Privacy Policy" })) {
      expect(link).toHaveAttribute("href", "/privacy");
    }
    // No example videos: the mockup and the demo show real Zoetale frames, always labelled.
    expect(screen.queryByText(/coming soon/)).not.toBeInTheDocument();
    expect(screen.getAllByText("Made with Zoetale")).toHaveLength(2);
    expect(screen.getByText("Made with Zoetale: sign up to make your own")).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(4);
    expect(screen.getByRole("radio", { name: /The lamb who wanted to fly/ })).toBeChecked();
    expect(screen.getByRole("button", { name: "Make it" })).toBeEnabled();
    expect(
      screen.queryByRole("navigation", { name: "Primary navigation" }),
    ).not.toBeInTheDocument();
  });

  it("offers the studio instead of signing in to a visitor with a session (M46)", async () => {
    mockApi({ "GET /auth/me": () => ME });
    renderWith(
      <SessionHintProvider hasSession>
        <LandingPage catalog={null} />
      </SessionHintProvider>,
    );

    const open = await screen.findAllByRole("link", { name: /Open studio/ });
    expect(open.length).toBeGreaterThan(1);
    for (const link of open) {
      expect(link).toHaveAttribute("href", "/app");
    }
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Request access/ })).not.toBeInTheDocument();
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it("shows the page and the settings to a signed-in, confirmed user", async () => {
    mockApi({ "GET /auth/me": () => ME });
    renderWith(<AuthGate>page content</AuthGate>);

    fireEvent.click(await screen.findByRole("button", { name: "Account and settings" }));
    expect(screen.getByText("page content")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Settings" })).toHaveTextContent("Ada");
  });

  it("opens and closes the responsive navigation with the keyboard", async () => {
    mockApi({ "GET /auth/me": () => ME });
    renderWith(<AuthGate>page content</AuthGate>);

    fireEvent.click(await screen.findByRole("button", { name: "Open navigation menu" }));
    expect(screen.getByRole("button", { name: "Close navigation menu" })).toBeInTheDocument();

    fireEvent.keyDown(document.activeElement ?? document, { key: "Escape" });
    expect(screen.queryByRole("button", { name: "Close navigation menu" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open navigation menu" })).toHaveFocus();
  });

  it("sends a signed-out visitor to sign in and back", async () => {
    mockLocation.pathname = "/app/series/s1/music";
    mockApi({ "GET /auth/me": unauthorized });
    renderWith(<AuthGate>secret</AuthGate>);

    await waitFor(() =>
      expect(mockRouter.replace).toHaveBeenCalledWith("/sign-in?next=%2Fapp%2Fseries%2Fs1%2Fmusic"),
    );
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  it("does not redirect again once the sign-in page opens over the studio", async () => {
    mockLocation.pathname = "/sign-in";
    mockApi({ "GET /auth/me": unauthorized });
    renderWith(<AuthGate>secret</AuthGate>);

    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it("asks for the age confirmation first", async () => {
    mockLocation.pathname = "/app";
    mockApi({ "GET /auth/me": () => ({ ...ME, is_age_confirmed: false }) });
    renderWith(<AuthGate>secret</AuthGate>);

    await waitFor(() =>
      expect(mockRouter.replace).toHaveBeenCalledWith("/confirm-age?next=%2Fapp"),
    );
    expect(screen.queryByText("secret")).not.toBeInTheDocument();
  });

  it("sends the user to sign in when any request finds the session gone", async () => {
    window.history.pushState({}, "", "/app/projects?view=cards");
    mockApi({ "GET /auth/me": () => ME, "GET /projects": unauthorized });
    renderWith(<AuthGate>page</AuthGate>);
    await screen.findByRole("button", { name: "Account and settings" });

    await expect(listProjects()).rejects.toThrow();

    expect(mockRouter.replace).toHaveBeenCalledWith(
      "/sign-in?next=%2Fapp%2Fprojects%3Fview%3Dcards",
    );
    window.history.pushState({}, "", "/");
  });

  it("leaves a public page alone when a request finds no session", async () => {
    mockApi({ "GET /auth/me": () => ME, "GET /projects": unauthorized });
    renderWith(<AuthGate>page</AuthGate>);
    await screen.findByRole("button", { name: "Account and settings" });
    window.history.pushState({}, "", "/pricing");

    await expect(listProjects()).rejects.toThrow();

    expect(mockRouter.replace).not.toHaveBeenCalled();
    window.history.pushState({}, "", "/");
  });

  it("signs out of all devices from the settings", async () => {
    const api = mockApi({ "GET /auth/me": () => ME, "POST /auth/logout-all": () => undefined });
    renderWith(<AuthGate>page</AuthGate>);

    fireEvent.click(await screen.findByRole("button", { name: "Account and settings" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign out of all devices" }));

    await waitFor(() => expect(api.callsTo("POST", "/auth/logout-all")).toHaveLength(1));
    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith("/"));
  });
});

describe("the sign-in pages", () => {
  it("explains why a sign-in was refused and offers Google", async () => {
    mockLocation.search = "error=not_allowed";
    mockApi({
      "GET /auth/config": () => ({ is_google_enabled: true, is_dev_login_enabled: false }),
    });
    renderWith(<SignInPage />);

    expect(screen.getByText(/not on the list of people/)).toBeInTheDocument();
    expect(screen.getByText(/Access is invite-only/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Welcome to Zoetale" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continue with Google" })).toHaveAttribute(
      "href",
      "http://api.test/api/v1/auth/google/login",
    );
    expect(screen.queryByText("Development sign-in")).not.toBeInTheDocument();
    // Apple and email are not built yet: focusable, marked disabled, and explained.
    const apple = screen.getByRole("button", { name: /Continue with Apple/ });
    expect(apple).toHaveAttribute("aria-disabled", "true");
    expect(apple).toHaveAccessibleDescription("Apple sign-in is coming soon");
    expect(screen.getByRole("button", { name: /Continue with email/ })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(screen.getByRole("link", { name: "Terms of Service" })).toHaveAttribute(
      "href",
      "/terms",
    );
    expect(screen.getByRole("link", { name: "Privacy Policy" })).toHaveAttribute(
      "href",
      "/privacy",
    );
    expect(screen.queryByText("Last used")).not.toBeInTheDocument();
  });

  it("sends Google the page to come back to (M46)", async () => {
    mockLocation.search = "next=%2Fapp%2Fseries%2Fs1%2Fepisodes";
    mockApi({
      "GET /auth/config": () => ({ is_google_enabled: true, is_dev_login_enabled: false }),
    });
    renderWith(<SignInPage />);

    expect(await screen.findByRole("link", { name: /Continue with Google/ })).toHaveAttribute(
      "href",
      "http://api.test/api/v1/auth/google/login?next=%2Fapp%2Fseries%2Fs1%2Fepisodes",
    );
  });

  it("marks Google as last used with the email this browser signed in with", async () => {
    document.cookie = "last_sign_in=google%3Aada%40example.com";
    mockApi({
      "GET /auth/config": () => ({ is_google_enabled: true, is_dev_login_enabled: false }),
    });
    renderWith(<SignInPage />);

    expect(await screen.findByText("Last used")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Continue with Google/ })).toHaveTextContent(
      "ada@example.com",
    );
    document.cookie = "last_sign_in=; max-age=0";
  });

  it("signs in by email in development and asks for the age confirmation", async () => {
    mockLocation.search = "next=%2Fapp%2Fseries";
    const api = mockApi({
      "GET /auth/config": () => ({ is_google_enabled: false, is_dev_login_enabled: true }),
      "POST /auth/dev-login": () => ({ ...ME, is_age_confirmed: false }),
    });
    renderWith(<SignInPage />);

    fireEvent.change(await screen.findByLabelText("Email"), {
      target: { value: "ada@example.com" },
    });
    expect(screen.getByText("Development")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() =>
      expect(mockRouter.replace).toHaveBeenCalledWith("/confirm-age?next=%2Fapp%2Fseries"),
    );
    expect(api.callsTo("POST", "/auth/dev-login")[0]?.body).toEqual({ email: "ada@example.com" });
    expect(screen.getByText(/not configured/)).toBeInTheDocument();
  });

  it("records the age confirmation and goes on", async () => {
    mockLocation.search = "next=%2Fapp%2Fprojects%2Fp1";
    const api = mockApi({ "POST /auth/confirm-age": () => ME });
    renderWith(<ConfirmAgePage />);

    const submit = screen.getByRole("button", { name: "Continue" });
    expect(submit).toBeDisabled();
    fireEvent.click(screen.getByLabelText("I am 18 or older."));
    fireEvent.click(submit);

    await waitFor(() => expect(api.callsTo("POST", "/auth/confirm-age")).toHaveLength(1));
    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith("/app/projects/p1"));
  });
});

describe("helpers", () => {
  it("follows only paths of the app after signing in", () => {
    expect(safeNextPath("/app/series/1")).toBe("/app/series/1");
    expect(safeNextPath("/pricing")).toBe("/pricing");
    // M46: an empty or invalid `next` goes to the studio's home.
    expect(safeNextPath("//evil.example")).toBe("/app");
    expect(safeNextPath("/\\evil.example")).toBe("/app");
    expect(safeNextPath("https://evil.example")).toBe("/app");
    expect(safeNextPath("")).toBe("/app");
    expect(safeNextPath(null)).toBe("/app");
    expect(redirectFor("signed_out", "/app/a b")).toBe("/sign-in?next=%2Fapp%2Fa%20b");
    expect(redirectFor("age_not_confirmed", "/app")).toBe("/confirm-age?next=%2Fapp");
  });

  it("reads the CSRF token from either cookie name", () => {
    expect(readCsrfToken("session=x; csrf=abc")).toBe("abc");
    expect(readCsrfToken("__Host-csrf=prod; other=1")).toBe("prod");
    expect(readCsrfToken("session=x")).toBeNull();
  });

  it("sends the CSRF token with every change", async () => {
    document.cookie = "csrf=token-1";
    const fetchSpy = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchSpy);
    const { signOut } = await import("@/lib/api-client");

    await signOut();

    const [, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("token-1");
    expect(init.credentials).toBe("same-origin");
  });
});
