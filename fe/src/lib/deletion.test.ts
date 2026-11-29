import { describe, expect, it } from "vitest";

import { getMessages } from "@/i18n/messages";
import type { CleanupGroup, CleanupVersion, DeletionPreview } from "@/lib/api-client";

import {
  cleanupKey,
  cleanupLabel,
  cleanupSelection,
  deletableRefs,
  toggled,
  toggledAll,
} from "./deletion";

const en = getMessages("en");
const az = getMessages("az");

function version(overrides: Partial<CleanupVersion> = {}): CleanupVersion {
  return {
    asset_type: "images",
    asset_id: "a-1",
    version: 2,
    scene_number: 3,
    line_number: null,
    image_kind: "scene",
    character_name: null,
    view: null,
    compilation_title: null,
    bytes: 1000,
    created_at: "2026-11-01T10:00:00Z",
    ...overrides,
  } as CleanupVersion;
}

describe("deletableRefs", () => {
  it("keeps only the items without a problem", () => {
    const preview = {
      items: [
        { type: "project", id: "p-1", name: "A", bytes: 10, problem: null, code: null },
        { type: "project", id: "p-2", name: "B", bytes: 20, problem: "A job runs.", code: "x" },
      ],
      total_bytes: 10,
    } as DeletionPreview;
    expect(deletableRefs(preview)).toEqual([{ type: "project", id: "p-1" }]);
  });
});

describe("toggled / toggledAll", () => {
  it("adds and removes one id", () => {
    expect([...toggled(new Set(["a"]), "b")]).toEqual(["a", "b"]);
    expect([...toggled(new Set(["a", "b"]), "a")]).toEqual(["b"]);
  });

  it("selects every id, or clears them when all are selected", () => {
    expect([...toggledAll(new Set(["a"]), ["a", "b"])].sort()).toEqual(["a", "b"]);
    expect([...toggledAll(new Set(["a", "b", "c"]), ["a", "b"])]).toEqual(["c"]);
    expect([...toggledAll(new Set(), [])]).toEqual([]);
  });
});

describe("cleanupLabel", () => {
  it("names scene media, lines, renders, compilations, and design views", () => {
    expect(cleanupLabel(version(), en)).toBe("Scene 3 · image v2");
    expect(cleanupLabel(version({ image_kind: "end_frame" }), en)).toBe("Scene 3 · end frame v2");
    expect(cleanupLabel(version({ asset_type: "clips", version: 4 }), en)).toBe(
      "Scene 3 · clip v4",
    );
    expect(
      cleanupLabel(version({ asset_type: "line-audio", line_number: 2, scene_number: 1 }), en),
    ).toBe("Line 2 of scene 1 · audio v2");
    expect(cleanupLabel(version({ asset_type: "renders", scene_number: null }), en)).toBe(
      "Final video v2",
    );
    expect(
      cleanupLabel(
        version({
          asset_type: "compilation-renders",
          scene_number: null,
          compilation_title: "Best",
        }),
        en,
      ),
    ).toBe("Compilation “Best” v2");
    expect(
      cleanupLabel(
        version({
          asset_type: "character-designs",
          scene_number: null,
          character_name: "Mira",
          view: "three_quarter",
        }),
        en,
      ),
    ).toBe("Mira · Three-quarter view v2");
  });

  it("uses ordinals in Azerbaijani", () => {
    expect(cleanupLabel(version(), az)).toContain("3-cü");
  });
});

describe("cleanupSelection", () => {
  it("collects the chosen versions of every group and their size", () => {
    const first = version({ asset_id: "a-1", bytes: 1000 });
    const second = version({ asset_id: "a-2", bytes: 500 });
    const third = version({ asset_type: "audio", asset_id: "a-3", bytes: 250 });
    const groups = [
      {
        owner_type: "project",
        owner_id: "p-1",
        title: "A",
        versions: [first, second],
        bytes: 1500,
      },
      { owner_type: "series", owner_id: "s-1", title: "B", versions: [third], bytes: 250 },
    ] as CleanupGroup[];
    const selected = new Set([cleanupKey(first), cleanupKey(third)]);
    expect(cleanupSelection(groups, selected)).toEqual({
      items: [
        { asset_type: "images", asset_id: "a-1" },
        { asset_type: "audio", asset_id: "a-3" },
      ],
      bytes: 1250,
    });
  });
});
