import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { activeNavHref } from "@/components/admin-shell";
import { ContentStatusBadge, JobStatusBadge, UserStatusBadge } from "@/components/status-badge";

describe("status badges", () => {
  it("name a job's status in words, coloured by what it means", () => {
    render(<JobStatusBadge status="failed" />);
    const badge = screen.getByText("Failed");
    expect(badge.className).toContain("bg-danger-surface");
  });

  it("show a queued job in reel (moving work), not as a warning", () => {
    render(<JobStatusBadge status="queued" />);
    expect(screen.getByText("Queued").className).toContain("bg-info-surface");
  });

  it("name a disabled account", () => {
    render(<UserStatusBadge status="disabled" />);
    expect(screen.getByText("Disabled")).toBeInTheDocument();
  });

  it("show a dash for a missing asset and words for a known status", () => {
    const { rerender } = render(<ContentStatusBadge status={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    rerender(<ContentStatusBadge status="pending_approval" />);
    expect(screen.getByText("Needs review")).toBeInTheDocument();
  });
});

describe("activeNavHref", () => {
  it("marks the section a page belongs to", () => {
    expect(activeNavHref("/")).toBe("/");
    expect(activeNavHref("/users")).toBe("/users");
    expect(activeNavHref("/users/abc")).toBe("/users");
    expect(activeNavHref("/projects/abc")).toBe("/jobs");
    expect(activeNavHref("/costs")).toBe("/costs");
  });
});
