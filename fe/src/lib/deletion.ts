import type { Messages } from "@/i18n/messages";
import type {
  CleanupGroup,
  CleanupRef,
  CleanupVersion,
  DeletionPreview,
  DeletionRef,
} from "@/lib/api-client";

/** The server takes at most this many items in one deletion (preview or delete). */
export const MAX_DELETION_ITEMS = 50;

/** The items of a preview that can be deleted now. */
export function deletableRefs(preview: DeletionPreview): DeletionRef[] {
  return preview.items
    .filter((item) => item.problem === null)
    .map((item) => ({ type: item.type, id: item.id }));
}

/** A set with `id` added or removed. */
export function toggled(selected: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(selected);
  if (next.has(id)) {
    next.delete(id);
  } else {
    next.add(id);
  }
  return next;
}

/** A set with every one of `ids` added, or (when all are in already) removed. */
export function toggledAll(selected: ReadonlySet<string>, ids: readonly string[]): Set<string> {
  const next = new Set(selected);
  const hasAll = ids.length > 0 && ids.every((id) => next.has(id));
  for (const id of ids) {
    if (hasAll) {
      next.delete(id);
    } else {
      next.add(id);
    }
  }
  return next;
}

/** "Scene 3 · image v2", "Line 2 of scene 1 · audio v3", "Mira · Main design v4": an old
 * version named from its structured fields. */
export function cleanupLabel(version: CleanupVersion, messages: Messages): string {
  const text = messages.cleanup.labels;
  const v = version.version;
  const atScene = (kind: string) =>
    version.scene_number === null ? kind : `${text.scene(version.scene_number)} · ${kind}`;
  switch (version.asset_type) {
    case "images":
      return atScene(version.image_kind === "end_frame" ? text.endFrame(v) : text.image(v));
    case "audio":
      return atScene(text.audio(v));
    case "clips":
      return atScene(text.clip(v));
    case "line-audio":
      return version.line_number !== null && version.scene_number !== null
        ? `${text.line(version.line_number, version.scene_number)} · ${text.audio(v)}`
        : atScene(text.audio(v));
    case "renders":
      return text.render(v);
    case "compilation-renders":
      return text.compilation(version.compilation_title ?? "", v);
    case "character-designs": {
      const views = text.views as Record<string, string>;
      const design = text.design(views[version.view ?? ""] ?? version.view ?? "", v);
      return version.character_name ? `${version.character_name} · ${design}` : design;
    }
    default:
      return text.unknown(v);
  }
}

/** The cleanup item of a version (`asset_type` + `asset_id`), and its key in a selection. */
export function cleanupRef(version: CleanupVersion): CleanupRef {
  return { asset_type: version.asset_type, asset_id: version.asset_id };
}

export function cleanupKey(version: CleanupVersion): string {
  return `${version.asset_type}:${version.asset_id}`;
}

/** The chosen versions of every group, and the space they take. */
export function cleanupSelection(
  groups: readonly CleanupGroup[],
  selected: ReadonlySet<string>,
): { items: CleanupRef[]; bytes: number } {
  const items: CleanupRef[] = [];
  let bytes = 0;
  for (const group of groups) {
    for (const version of group.versions) {
      if (selected.has(cleanupKey(version))) {
        items.push(cleanupRef(version));
        bytes += version.bytes;
      }
    }
  }
  return { items, bytes };
}
