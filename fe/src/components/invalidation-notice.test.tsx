import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { InvalidationRead } from "@/lib/api-client";

import { InvalidationNotice } from "./invalidation-notice";

describe("InvalidationNotice", () => {
  it("names each stale item and why", () => {
    const invalidations: InvalidationRead[] = [
      {
        item_type: "line_audio",
        item_id: "a-1",
        reason: "voice_changed",
        project_id: "p-1",
        details: null,
      },
    ];

    render(<InvalidationNotice invalidations={invalidations} onDismiss={vi.fn()} />);

    expect(screen.getByText("Line audio: the voice or its style changed")).toBeInTheDocument();
  });
});
