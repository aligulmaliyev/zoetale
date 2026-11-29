import { fireEvent, render, screen } from "@testing-library/react";
import type { AnchorHTMLAttributes, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { GuardedLink, UnsavedChangesProvider, useReportUnsavedChanges } from "./unsaved-changes";

const { navigate } = vi.hoisted(() => ({ navigate: vi.fn() }));

// Mimics next/link: calls onNavigate for client-side navigation, which it may cancel.
vi.mock("next/link", () => ({
  default: ({
    href,
    onNavigate,
    children,
    ...rest
  }: AnchorHTMLAttributes<HTMLAnchorElement> & {
    href: string;
    onNavigate?: (event: { preventDefault: () => void }) => void;
    children: ReactNode;
  }) => (
    <a
      href={href}
      {...rest}
      onClick={(event) => {
        event.preventDefault();
        let isPrevented = false;
        onNavigate?.({ preventDefault: () => (isPrevented = true) });
        if (!isPrevented) {
          navigate(href);
        }
      }}
    >
      {children}
    </a>
  ),
}));

function Page({ isDirty }: { isDirty: boolean }) {
  useReportUnsavedChanges(isDirty);
  return <GuardedLink href="/">All projects</GuardedLink>;
}

function renderPage(isDirty: boolean) {
  return render(
    <UnsavedChangesProvider>
      <Page isDirty={isDirty} />
    </UnsavedChangesProvider>,
  );
}

afterEach(() => {
  navigate.mockReset();
  vi.restoreAllMocks();
});

describe("unsaved changes guard", () => {
  it("navigates without asking when nothing is unsaved", () => {
    const confirm = vi.spyOn(window, "confirm");
    renderPage(false);
    fireEvent.click(screen.getByRole("link", { name: "All projects" }));
    expect(confirm).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("stays on the page when the user cancels", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderPage(true);
    fireEvent.click(screen.getByRole("link", { name: "All projects" }));
    expect(confirm).toHaveBeenCalledWith(
      "You have unsaved scene edits. Leave this page and lose them?",
    );
    expect(navigate).not.toHaveBeenCalled();
  });

  it("navigates when the user confirms leaving", () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderPage(true);
    fireEvent.click(screen.getByRole("link", { name: "All projects" }));
    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("blocks page unload while dirty and stops after the page unmounts", () => {
    const { unmount } = renderPage(true);
    const whileDirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(whileDirty);
    expect(whileDirty.defaultPrevented).toBe(true);

    unmount();
    const afterUnmount = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(afterUnmount);
    expect(afterUnmount.defaultPrevented).toBe(false);
  });

  it("resets when the page reports it is clean again", () => {
    const { rerender } = renderPage(true);
    rerender(
      <UnsavedChangesProvider>
        <Page isDirty={false} />
      </UnsavedChangesProvider>,
    );
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(false);
  });
});
