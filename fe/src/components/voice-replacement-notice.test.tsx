import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { VoiceReplacementRead } from "@/lib/api-client";

import { VoiceReplacementNotice } from "./voice-replacement-notice";

function replacement(overrides: Partial<VoiceReplacementRead>): VoiceReplacementRead {
  return {
    id: "r-1",
    series_id: "s-1",
    project_id: null,
    character_id: null,
    character_name: null,
    previous_voice: "en-US-AriaNeural",
    new_voice: "Kore",
    reason: "edge_tts_removed",
    created_at: "2026-09-30T12:00:00Z",
    ...overrides,
  };
}

const replacements = [
  replacement({}),
  replacement({
    id: "r-2",
    character_id: "c-1",
    character_name: "Mira",
    previous_voice: "en-US-GuyNeural",
    new_voice: "Achernar",
  }),
];

describe("VoiceReplacementNotice", () => {
  it("names the narrator or the character and both voices, and why", () => {
    render(
      <VoiceReplacementNotice
        replacements={replacements}
        isDismissing={false}
        dismissError={null}
        onDismiss={() => {}}
      />,
    );
    expect(screen.getByText("Narrator: en-US-AriaNeural → Kore")).toBeInTheDocument();
    expect(screen.getByText("Mira: en-US-GuyNeural → Achernar")).toBeInTheDocument();
    expect(screen.getByText(/Microsoft Edge TTS was removed/)).toBeInTheDocument();
  });

  it("dismisses every shown notice", () => {
    const onDismiss = vi.fn();
    render(
      <VoiceReplacementNotice
        replacements={replacements}
        isDismissing={false}
        dismissError={null}
        onDismiss={onDismiss}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(onDismiss).toHaveBeenCalledWith(["r-1", "r-2"]);
  });

  it("disables the button while dismissing", () => {
    render(
      <VoiceReplacementNotice
        replacements={replacements}
        isDismissing={true}
        dismissError={null}
        onDismiss={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: /Dismissing/ })).toBeDisabled();
  });

  it("shows nothing without a replacement", () => {
    const { container } = render(
      <VoiceReplacementNotice
        replacements={[]}
        isDismissing={false}
        dismissError={null}
        onDismiss={() => {}}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
