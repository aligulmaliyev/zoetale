import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StageStepper } from "./stage-stepper";

describe("StageStepper", () => {
  it("uses amber for the current stage and green for completed stages", () => {
    render(
      <StageStepper projectId="project-1" projectStage="storyboard" activeStage="storyboard" />,
    );

    const storyboard = screen.getByRole("link", { name: /Storyboard/ });
    const script = screen.getByRole("link", { name: /Script/ });
    expect(storyboard).toHaveClass("bg-accent-surface");
    expect(script).not.toHaveClass("bg-accent-surface");
    expect(script.querySelector('[aria-hidden="true"]')).toHaveClass("bg-success");
  });
});

describe("StageStepper while the storyboard is reviewed", () => {
  it("opens the voiceover beside the storyboard and keeps later stages locked", () => {
    render(
      <StageStepper projectId="project-1" projectStage="storyboard" activeStage="storyboard" />,
    );

    expect(screen.getByRole("link", { name: /Voiceover/ })).toHaveAttribute(
      "href",
      "/app/projects/project-1/voiceover",
    );
    expect(screen.queryByRole("link", { name: /Animation/ })).not.toBeInTheDocument();
  });
});
