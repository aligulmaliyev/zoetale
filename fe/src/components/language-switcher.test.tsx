import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { StatusBadge } from "@/components/status-badge";
import { LocaleProvider } from "@/i18n/locale-provider";
import type { Locale } from "@/i18n/locales";
import { mockRouter } from "@/test/router";

import { LanguageSwitcher } from "./language-switcher";

function renderIn(locale: Locale) {
  return render(
    <LocaleProvider initialLocale={locale}>
      <LanguageSwitcher />
      <StatusBadge status="pending_approval" />
    </LocaleProvider>,
  );
}

afterEach(() => {
  document.cookie = "locale=; path=/; max-age=0";
});

describe("LanguageSwitcher", () => {
  it("shows every language by its own name and marks the current one", () => {
    renderIn("en");

    expect(screen.getByRole("group", { name: "Language" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "en · English" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "az · Azərbaycanca" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByText("Needs review")).toBeInTheDocument();
  });

  it("switches the interface at once, remembers the choice, and refreshes the server parts", () => {
    renderIn("en");

    fireEvent.click(screen.getByRole("button", { name: "az · Azərbaycanca" }));

    expect(screen.getByText("Təsdiq gözləyir")).toBeInTheDocument();
    expect(screen.queryByText("Needs review")).not.toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Dil" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "az · Azərbaycanca" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(document.cookie).toContain("locale=az");
    expect(mockRouter.refresh).toHaveBeenCalledTimes(1);
  });

  it("starts in the language the server rendered", () => {
    renderIn("az");

    expect(screen.getByText("Təsdiq gözləyir")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "az · Azərbaycanca" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });
});

describe("without a provider", () => {
  it("renders in English", () => {
    render(<StatusBadge status="approved" />);

    expect(screen.getByText("Approved")).toBeInTheDocument();
  });
});
