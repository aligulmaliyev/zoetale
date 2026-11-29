import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "@/components/ui/toast";
import { queryKeys } from "@/lib/query-keys";
import { makeImage, makeProject, makeScene, PROJECT_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { ApprovePendingButton } from "./approve-pending-button";

afterEach(() => {
  vi.unstubAllGlobals();
});

function project(statuses: ("pending_approval" | "approved")[]) {
  return makeProject({
    stage: "storyboard",
    scenes: statuses.map((status, index) =>
      makeScene({
        id: `s${index}`,
        position: index,
        current_image: makeImage({ id: `i${index}`, scene_id: `s${index}`, status }),
      }),
    ),
  });
}

function renderButton(value: ReturnType<typeof project>) {
  const queryClient = new QueryClient();
  queryClient.setQueryData(queryKeys.project(value.id), value);
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ApprovePendingButton project={value} kind="images" />
      </ToastProvider>
    </QueryClientProvider>,
  );
}

describe("ApprovePendingButton", () => {
  it("approves every waiting image in one request", async () => {
    const api = mockApi({
      [`POST /projects/${PROJECT_ID}/images/approve`]: () =>
        project(["approved", "approved", "approved"]),
    });
    renderButton(project(["pending_approval", "approved", "pending_approval"]));

    fireEvent.click(screen.getByRole("button", { name: "Approve all 2 waiting" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `/projects/${PROJECT_ID}/images/approve`)).toHaveLength(1),
    );
    expect(await screen.findByText("2 items approved.")).toBeInTheDocument();
  });

  it("is hidden while nothing waits", () => {
    mockApi({});
    renderButton(project(["approved"]));
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
