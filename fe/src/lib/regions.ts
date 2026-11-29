import type {
  CharacterRead,
  CharacterRegionEdit,
  ClipSourceOptionRead,
  SceneRead,
} from "@/lib/api-client";
import { sourceProblem } from "@/lib/video";

/**
 * Where each character shown in an episode scene is on its image (M26): boxes as the API
 * stores them, `[ymin, xmin, ymax, xmax]` in 0–1000 of the image's height and width. A
 * lip-sync clip with several characters routes each one's voice to its box.
 */
export type Box = readonly [number, number, number, number];

export const REGION_SCALE = 1000;
/** The smallest side a box can be dragged to. */
export const MIN_BOX_SIDE = 40;
/** One arrow key press, in 0–1000 units. */
export const KEY_STEP = 10;

export interface RegionRow {
  characterId: string;
  name: string;
  /** Null: not in the picture, or not found yet. */
  box: Box | null;
  /** Speaks at least one of the scene's lines (needs a box for lip-sync). */
  isSpeaking: boolean;
  source: "detected" | "edited" | null;
}

/**
 * Whether a clip card shows the characters' boxes. Lip-sync needs them only with more than
 * one character in the picture. They are shown on such an episode scene with an approved
 * image whatever its source, so they can be found before lip-sync is chosen, unless lip-sync
 * cannot be used for another reason (the role, this server, who is shown or speaks). While
 * the estimate (`lipSync`, the scene's lip-sync option) loads: only on a lip-sync scene.
 */
export function showsRegions(
  scene: SceneRead,
  isEpisode: boolean,
  lipSync: ClipSourceOptionRead | null,
): boolean {
  if (!isEpisode || scene.character_ids.length < 2 || scene.current_image?.status !== "approved") {
    return false;
  }
  if (lipSync === null) {
    return scene.clip_source === "lip_sync";
  }
  const problem = sourceProblem(lipSync);
  return problem === null || problem === "regions_missing" || problem === "audio_not_approved";
}

export function toBox(value: readonly number[] | null | undefined): Box | null {
  if (!value || value.length !== 4) {
    return null;
  }
  const [ymin, xmin, ymax, xmax] = value;
  return [ymin, xmin, ymax, xmax];
}

/** The shown characters in the scene's order, with their boxes on the current image. */
export function regionRows(scene: SceneRead, cast: readonly CharacterRead[]): RegionRow[] {
  const regions = scene.current_image?.character_regions ?? [];
  const speakers = new Set(scene.lines.map((line) => line.character_id));
  return scene.character_ids.map((characterId) => {
    const region = regions.find((item) => item.character_id === characterId);
    return {
      characterId,
      name: cast.find((character) => character.id === characterId)?.name ?? "",
      box: toBox(region?.box),
      isSpeaking: speakers.has(characterId),
      source: region?.source ?? null,
    };
  });
}

/** Whether the image's characters have been found (or drawn) at all. */
export function hasRegions(scene: SceneRead): boolean {
  return (scene.current_image?.character_regions ?? null) !== null;
}

/** Speaking characters without a box: lip-sync cannot route their voice. */
export function missingSpeakers(rows: readonly RegionRow[]): RegionRow[] {
  return rows.filter((row) => row.isSpeaking && row.box === null);
}

/** What `PATCH .../image/regions` takes: every shown character, a box or null. */
export function regionEdits(rows: readonly RegionRow[]): CharacterRegionEdit[] {
  return rows.map((row) => ({ character_id: row.characterId, box: row.box ? [...row.box] : null }));
}

export function sameBoxes(left: readonly RegionRow[], right: readonly RegionRow[]): boolean {
  return (
    left.length === right.length &&
    left.every((row, index) => {
      const other = right[index];
      return (
        other !== undefined &&
        row.characterId === other.characterId &&
        JSON.stringify(row.box) === JSON.stringify(other.box)
      );
    })
  );
}

/** Position and size in percent of the image (CSS), for a box drawn over it. */
export function boxPercent(box: Box): { top: string; left: string; height: string; width: string } {
  const [ymin, xmin, ymax, xmax] = box;
  const percent = (value: number) => `${value / (REGION_SCALE / 100)}%`;
  return {
    top: percent(ymin),
    left: percent(xmin),
    height: percent(ymax - ymin),
    width: percent(xmax - xmin),
  };
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(Math.round(value), low), high);
}

/** The box moved by (dy, dx), kept inside the image with its size. */
export function moveBox(box: Box, dy: number, dx: number): Box {
  const [ymin, xmin, ymax, xmax] = box;
  const height = ymax - ymin;
  const width = xmax - xmin;
  const top = clamp(ymin + dy, 0, REGION_SCALE - height);
  const left = clamp(xmin + dx, 0, REGION_SCALE - width);
  return [top, left, top + height, left + width];
}

/** The box with its bottom-right corner moved by (dy, dx), never smaller than
 * `MIN_BOX_SIDE` and never past the image. */
export function resizeBox(box: Box, dy: number, dx: number): Box {
  const [ymin, xmin, ymax, xmax] = box;
  return [
    ymin,
    xmin,
    clamp(ymax + dy, ymin + MIN_BOX_SIDE, REGION_SCALE),
    clamp(xmax + dx, xmin + MIN_BOX_SIDE, REGION_SCALE),
  ];
}

/** A first box for a character drawn by hand: its share of the width, in scene order. */
export function defaultBox(index: number, count: number): Box {
  const width = REGION_SCALE / Math.max(count, 1);
  const left = Math.round(index * width);
  return [150, left, 900, Math.round(left + width)];
}
