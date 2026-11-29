import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { en } from "@/i18n/messages/en";
import { makeCharacter, makeSeries } from "@/test/fixtures";

import { SetupChecklist, setupSteps } from "./setup-checklist";

describe("setupSteps", () => {
  it("marks the look, a ready character, and an episode as done", () => {
    const fresh = setupSteps(makeSeries(), 0, en);
    expect(fresh.map((step) => step.isDone)).toEqual([false, false, false]);

    const series = makeSeries({
      style_prompt: "flat cartoon",
      characters: [
        makeCharacter({ id: "a", name: "Ada" }),
        makeCharacter({ id: "b", name: "Bo", is_archived: true }),
      ],
    });
    const steps = setupSteps(series, 2, en);
    expect(steps.map((step) => step.isDone)).toEqual([true, true, true]);
    expect(steps[1].description).toBe("1 character is ready.");
  });
});

describe("SetupChecklist", () => {
  it("links every step and says which are done", () => {
    const steps = setupSteps(makeSeries({ style_prompt: "flat" }), 0, en);
    render(<SetupChecklist seriesId="s-1" steps={steps} />);

    expect(screen.getByRole("link", { name: "Open Settings" })).toHaveTextContent("(Done)");
    expect(screen.getByRole("link", { name: "Open Characters" })).toHaveAttribute(
      "href",
      "/app/series/s-1/characters",
    );
    expect(screen.getByRole("link", { name: "Open Episodes" })).toHaveTextContent("(To do)");
  });
});
