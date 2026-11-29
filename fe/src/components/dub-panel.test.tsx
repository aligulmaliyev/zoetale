import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeProject, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";
import { mockRouter } from "@/test/router";

import { DubPanel } from "./dub-panel";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DubPanel", () => {
  it("makes a copy in another language and opens it", async () => {
    const api = mockApi({
      [`POST /projects/${PROJECT_ID}/dub`]: () => ({
        id: "job-1",
        job_type: "dub_project",
        status: "queued",
        project_id: "copy-1",
        series_id: null,
        target_id: null,
      }),
    });
    render(<DubPanel project={makeProject({ language: "en-US" })} />);

    const language = screen.getByLabelText("Language");
    expect(screen.queryByRole("option", { name: "English (UK)" })).not.toBeInTheDocument();
    fireEvent.change(language, { target: { value: "tr-TR" } });
    fireEvent.click(screen.getByRole("button", { name: "Make the copy" }));

    await waitFor(() =>
      expect(mockRouter.push).toHaveBeenCalledWith("/app/projects/copy-1/script"),
    );
    expect(api.callsTo("POST", `/projects/${PROJECT_ID}/dub`)[0]?.body).toEqual({
      language: "tr-TR",
    });
  });
});
