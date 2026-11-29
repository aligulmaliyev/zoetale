import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockApi } from "@/test/mock-api";

import { StyleImageUploader } from "./style-image-uploader";

afterEach(() => {
  vi.unstubAllGlobals();
});

function errorResponse(status: number, code: string, message: string) {
  return new Response(JSON.stringify({ error: { code, message, details: {} } }), { status });
}

function renderUploader() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StyleImageUploader seriesId="s-1" images={[]} />
    </QueryClientProvider>,
  );
}

function upload(fileName: string) {
  const input = screen.getByLabelText("Upload image");
  fireEvent.change(input, { target: { files: [new File(["x"], fileName)] } });
}

describe("StyleImageUploader", () => {
  it("explains a file that is too large", async () => {
    mockApi({
      "POST /series/s-1/style-images": () =>
        errorResponse(413, "payload_too_large", "A style image is at most 10 MB."),
    });
    renderUploader();
    upload("huge.png");

    expect(await screen.findByText("“huge.png” wasn't uploaded")).toBeInTheDocument();
    expect(screen.getByText(/larger than 10 MB/)).toBeInTheDocument();
  });

  it("shows the server's reason for a file that is not an image", async () => {
    mockApi({
      "POST /series/s-1/style-images": () =>
        errorResponse(422, "invalid_input", "A style image must be a PNG, JPEG, or WEBP file."),
    });
    renderUploader();
    upload("notes.txt");

    expect(
      await screen.findByText("A style image must be a PNG, JPEG, or WEBP file."),
    ).toBeInTheDocument();
  });
});
