import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { makeScene } from "@/test/fixtures";

import { ScriptAssistant } from "./script-assistant";

describe("ScriptAssistant", () => {
  it("shows checks and links to scenes that need attention", () => {
    render(
      <ScriptAssistant
        isEpisode={false}
        scenes={[
          makeScene({ id: "scene-1", narration: "", image_prompt: "", script_status: "draft" }),
          makeScene({ id: "scene-2", script_status: "approved" }),
        ]}
      />,
    );

    expect(screen.getByRole("heading", { name: "Script assistant" })).toBeInTheDocument();
    expect(screen.getByText("1 scene still needs spoken text")).toBeInTheDocument();
    expect(screen.getByText("1 scene still needs an image prompt")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review scene 1" })).toHaveAttribute(
      "href",
      "#script-scene-scene-1",
    );
    expect(screen.getAllByText("Review")).toHaveLength(3);
  });
});
