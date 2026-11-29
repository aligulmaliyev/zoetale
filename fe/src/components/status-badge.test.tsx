import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ContentStatus } from "@/lib/api-client";

import { StatusBadge } from "./status-badge";

describe("StatusBadge", () => {
  it.each<[ContentStatus, string]>([
    ["draft", "Draft"],
    ["generating", "Generating"],
    ["pending_approval", "Needs review"],
    ["approved", "Approved"],
    ["failed", "Failed"],
  ])("shows a readable label for %s", (status, label) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("uses a distinct tone per status", () => {
    const { container, rerender } = render(<StatusBadge status="approved" />);
    const approvedClasses = container.firstElementChild?.className;
    rerender(<StatusBadge status="failed" />);
    expect(container.firstElementChild?.className).not.toBe(approvedClasses);
  });

  it("uses the agreed semantic colors", () => {
    const { container, rerender } = render(<StatusBadge status="pending_approval" />);
    expect(container.firstElementChild?.className).toContain("bg-accent-surface");
    rerender(<StatusBadge status="generating" />);
    expect(container.firstElementChild?.className).toContain("bg-info-surface");
    rerender(<StatusBadge status="approved" />);
    expect(container.firstElementChild?.className).toContain("bg-success-surface");
    rerender(<StatusBadge status="failed" />);
    expect(container.firstElementChild?.className).toContain("bg-danger-surface");
  });

  it("blinks its tally light only while generating", () => {
    const { container, rerender } = render(<StatusBadge status="generating" />);
    expect(container.querySelector('[class*="animate-tally"]')).not.toBeNull();
    rerender(<StatusBadge status="pending_approval" />);
    expect(container.querySelector('[class*="animate-tally"]')).toBeNull();
  });
});
