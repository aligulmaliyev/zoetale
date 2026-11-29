import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { LocationRead, SceneRead } from "@/lib/api-client";
import { makeImage, makeScene, makeSeries, SERIES_ID } from "@/test/fixtures";
import { mockApi } from "@/test/mock-api";

import { SceneLocation } from "./scene-location";
import { MAX_LOCATIONS, SeriesLocations } from "./series-locations";
import { ToastProvider } from "./ui/toast";

function location(overrides: Partial<LocationRead> = {}): LocationRead {
  return {
    id: "location-1",
    position: 0,
    name: "Harbor",
    description: "A small harbor at dawn.",
    file_url: "/locations/location-1/file",
    created_at: "2026-09-28T10:00:00Z",
    ...overrides,
  };
}

function errorResponse(status: number, code: string, message: string) {
  return new Response(JSON.stringify({ error: { code, message, details: {} } }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderWithClient(node: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>{node}</ToastProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SeriesLocations", () => {
  it("adds a location from an image once it has a name", async () => {
    const api = mockApi({
      [`GET /series/${SERIES_ID}`]: () => makeSeries(),
      [`POST /series/${SERIES_ID}/locations`]: () => location(),
    });
    renderWithClient(<SeriesLocations seriesId={SERIES_ID} />);

    expect(await screen.findByText(/No locations yet/)).toBeInTheDocument();
    const add = screen.getByRole("button", { name: "Add location" });
    fireEvent.change(screen.getByLabelText("Image"), {
      target: { files: [new File(["png"], "harbor.png", { type: "image/png" })] },
    });
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " Harbor " } });
    fireEvent.click(add);

    await waitFor(() =>
      expect(api.callsTo("POST", `/series/${SERIES_ID}/locations`)).toHaveLength(1),
    );
  });

  it("renames a location", async () => {
    const api = mockApi({
      [`GET /series/${SERIES_ID}`]: () => makeSeries({ locations: [location()] }),
      ["PATCH /locations/location-1"]: () => location({ name: "Old harbor" }),
    });
    renderWithClient(<SeriesLocations seriesId={SERIES_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: "Edit “Harbor”" }));
    fireEvent.change(screen.getByDisplayValue("Harbor"), { target: { value: "Old harbor" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.callsTo("PATCH", "/locations/location-1")).toHaveLength(1));
    expect(api.callsTo("PATCH", "/locations/location-1")[0]?.body).toEqual({
      name: "Old harbor",
      description: "A small harbor at dawn.",
    });
  });

  it("says why a location in use can't be deleted", async () => {
    mockApi({
      [`GET /series/${SERIES_ID}`]: () => makeSeries({ locations: [location()] }),
      ["DELETE /locations/location-1"]: () =>
        errorResponse(409, "invalid_transition", "A scene is set in this location."),
    });
    renderWithClient(<SeriesLocations seriesId={SERIES_ID} />);

    fireEvent.click(await screen.findByRole("button", { name: "Delete “Harbor”" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete location" }));

    expect(await screen.findByText(/A scene is set in this location/)).toBeInTheDocument();
  });

  it("hides the form when the series is full", async () => {
    const locations = Array.from({ length: MAX_LOCATIONS }, (_, index) =>
      location({ id: `location-${index}`, name: `Place ${index}`, position: index }),
    );
    mockApi({ [`GET /series/${SERIES_ID}`]: () => makeSeries({ locations }) });
    renderWithClient(<SeriesLocations seriesId={SERIES_ID} />);

    expect(await screen.findByText(/at most 20 locations/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add location" })).not.toBeInTheDocument();
  });
});

describe("SceneLocation", () => {
  function scene(overrides: Partial<SceneRead> = {}): SceneRead {
    return makeScene({
      id: "scene-1",
      current_image: makeImage({ id: "image-1", scene_id: "scene-1", status: "approved" }),
      ...overrides,
    });
  }

  it("sets the scene in a location", async () => {
    mockApi({});
    const onChange = vi.fn(async () => undefined);
    renderWithClient(
      <SceneLocation
        seriesId={SERIES_ID}
        scene={scene()}
        locations={[location()]}
        isDisabled={false}
        onChange={onChange}
      />,
    );

    fireEvent.change(screen.getByLabelText("Location"), { target: { value: "location-1" } });
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("location-1"));
  });

  it("saves an approved scene image as a location", async () => {
    const api = mockApi({
      [`POST /series/${SERIES_ID}/locations/from-scene`]: () => location({ name: "Kitchen" }),
    });
    renderWithClient(
      <SceneLocation
        seriesId={SERIES_ID}
        scene={scene()}
        locations={[]}
        isDisabled={false}
        onChange={vi.fn(async () => undefined)}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Save as location" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Kitchen" } });
    fireEvent.click(screen.getByRole("button", { name: "Save as location" }));

    await waitFor(() =>
      expect(api.callsTo("POST", `/series/${SERIES_ID}/locations/from-scene`)).toHaveLength(1),
    );
    expect(api.callsTo("POST", `/series/${SERIES_ID}/locations/from-scene`)[0]?.body).toEqual({
      scene_id: "scene-1",
      name: "Kitchen",
      description: "",
    });
    expect(await screen.findByText("“Kitchen” is saved as a location.")).toBeInTheDocument();
  });

  it("offers no save for an image that isn't approved", () => {
    mockApi({});
    renderWithClient(
      <SceneLocation
        seriesId={SERIES_ID}
        scene={scene({
          current_image: makeImage({ id: "image-1", scene_id: "scene-1" }),
        })}
        locations={[]}
        isDisabled={false}
        onChange={vi.fn(async () => undefined)}
      />,
    );

    expect(screen.queryByRole("button", { name: "Save as location" })).not.toBeInTheDocument();
  });
});
