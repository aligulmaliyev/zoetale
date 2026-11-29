import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApprovalSummary } from "./approval-summary";

describe("ApprovalSummary", () => {
  it("shows how many scenes are approved", () => {
    render(<ApprovalSummary approvedCount={7} totalCount={9} />);
    expect(screen.getByText("7 of 9 approved")).toBeInTheDocument();
    const progress = screen.getByRole("progressbar");
    expect(progress).toHaveAttribute("aria-valuenow", "7");
    expect(progress).toHaveAttribute("aria-valuemax", "9");
  });

  it("explains what is missing until every scene is approved", () => {
    render(<ApprovalSummary approvedCount={7} totalCount={9} />);
    expect(screen.getByText("Approve every scene to continue.")).toBeInTheDocument();
  });

  it("drops the hint once everything is approved", () => {
    render(<ApprovalSummary approvedCount={9} totalCount={9} />);
    expect(screen.getByText("9 of 9 approved")).toBeInTheDocument();
    expect(screen.queryByText("Approve every scene to continue.")).not.toBeInTheDocument();
  });
});
