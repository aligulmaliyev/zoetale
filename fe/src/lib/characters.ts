import type { Messages } from "@/i18n/messages";
import type {
  CharacterDesignAssetRead,
  CharacterRead,
  CharacterView,
  SeriesRead,
} from "@/lib/api-client";

/** The order the backend uses for design views and reference images (CLAUDE.md §8). */
export const DESIGN_VIEWS: readonly CharacterView[] = ["main", "three_quarter", "side", "back"];
export const TURNAROUND_VIEWS: readonly CharacterView[] = ["three_quarter", "side", "back"];

/** Mirrors `MAX_CAST_PER_EPISODE` (backend): an episode's cast has 1–6 characters. */
export const MAX_CAST_SIZE = 6;

/** Mirrors `MAX_NARRATION_CAST` (backend, M34): library characters per narration project. */
export const MAX_NARRATION_CAST = 4;

/** A character as scene chips and toggles show it: a series character or (M34) a library one. */
export type ShownCharacter = Pick<CharacterRead, "id" | "name" | "designs">;

/**
 * Mirrors the default of `IMAGE_MAX_CHARACTER_REFERENCES`: design views sent per scene image
 * (Nano Banana 2 accepts up to 4 images of characters).
 */
export const CHARACTER_REFERENCE_BUDGET = 4;

export function currentDesign(
  character: Pick<CharacterRead, "designs">,
  view: CharacterView,
): CharacterDesignAssetRead | null {
  return character.designs.find((design) => design.view === view) ?? null;
}

function isApproved(design: CharacterDesignAssetRead | null): boolean {
  return design?.status === "approved";
}

/** M34b: no letter at all (empty, or "." typed only to get past a form). */
export function isLookMissing(text: string): boolean {
  return !/\p{L}/u.test(text);
}

/** M34b: whether changing the look sends designs back to draft (a main in review or approved). */
export function lookChangeSendsDesignsToDraft(character: Pick<CharacterRead, "designs">): boolean {
  const status = currentDesign(character, "main")?.status;
  return status === "approved" || status === "pending_approval";
}

export function approvedTurnaroundCount(character: Pick<CharacterRead, "designs">): number {
  return TURNAROUND_VIEWS.filter((view) => isApproved(currentDesign(character, view))).length;
}

/** Mirrors the backend: a view needs generating when it has none, a draft, or a failed one. */
export function needsDesign(character: Pick<CharacterRead, "designs">, view: CharacterView) {
  const status = currentDesign(character, view)?.status;
  return status === undefined || status === "draft" || status === "failed";
}

/** The turnaround views "Generate turnaround" would queue. */
export function turnaroundViewsToGenerate(character: Pick<CharacterRead, "designs">) {
  return TURNAROUND_VIEWS.filter((view) => needsDesign(character, view));
}

/**
 * Why a character is not ready for a cast, one short reason each ("Turnaround: 1 of 3
 * approved", "No valid voice"); empty when it is ready.
 */
export function readinessIssues(
  character: Pick<CharacterRead, "designs" | "is_voice_valid">,
  messages: Messages,
): string[] {
  const text = messages.character.readiness;
  const issues: string[] = [];
  if (!isApproved(currentDesign(character, "main"))) {
    issues.push(text.mainNotApproved);
  }
  const turnaround = approvedTurnaroundCount(character);
  if (turnaround < TURNAROUND_VIEWS.length) {
    issues.push(text.turnaround(turnaround, TURNAROUND_VIEWS.length));
  }
  if (!character.is_voice_valid) {
    issues.push(text.noVoice);
  }
  return issues;
}

/** Ready and not archived: may join a cast. */
export function canJoinCast(character: CharacterRead): boolean {
  return character.is_ready && !character.is_archived;
}

/** Why a library character cannot join a narration cast (M34), or null when it can. */
export function narrationCastIssue(
  character: Pick<CharacterRead, "designs" | "is_archived">,
): "archived" | "noMain" | null {
  if (character.is_archived) {
    return "archived";
  }
  return isApproved(currentDesign(character, "main")) ? null : "noMain";
}

/** The design views a character has approved right now (a library character may have only its main). */
export function approvedViewCount(character: Pick<CharacterRead, "designs">): number {
  return DESIGN_VIEWS.filter((view) => isApproved(currentDesign(character, view))).length;
}

export function activeCharacters(series: Pick<SeriesRead, "characters">): CharacterRead[] {
  return series.characters.filter((character) => !character.is_archived);
}

export function archivedCharacters(series: Pick<SeriesRead, "characters">): CharacterRead[] {
  return series.characters.filter((character) => character.is_archived);
}

/** The form a character gallery opens at once (`?add=`). Pure: server pages call it. */
export type AddMode = "describe" | "photos" | "library";

export function toAddMode(value: string | string[] | undefined): AddMode | null {
  return value === "describe" || value === "photos" || value === "library" ? value : null;
}

/** One or two letters for an avatar without an image ("Mira Stone" → "MS"). */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters =
    words.length > 1 ? [words[0][0], words[1][0]] : [...(words[0] ?? "?")].slice(0, 2);
  return letters.join("").toUpperCase();
}

const AVATAR_TONES = [
  "bg-surface-subtle text-foreground",
  "bg-surface text-muted-strong",
  "bg-primary/10 text-foreground",
  "bg-border text-foreground",
  "bg-surface-subtle text-muted-strong",
  "bg-surface text-foreground",
] as const;

/** The same tone for the same name on every page. */
export function avatarTone(name: string): string {
  let hash = 0;
  for (const char of name) {
    hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  }
  return AVATAR_TONES[hash % AVATAR_TONES.length];
}

/**
 * How many design views each shown character sends as references (mirrors
 * `select_reference_views`): with `n` characters and a budget `B`, `n >= B` gives the first
 * `B` one view each and the rest none; otherwise each gets `B // n` and the first `B % n` one
 * more, at most one per view.
 */
export function referenceViewCounts(
  characterCount: number,
  budget: number = CHARACTER_REFERENCE_BUDGET,
): number[] {
  if (characterCount === 0) {
    return [];
  }
  if (characterCount >= budget) {
    return Array.from({ length: characterCount }, (_, index) => (index < budget ? 1 : 0));
  }
  const base = Math.floor(budget / characterCount);
  const extra = budget % characterCount;
  return Array.from({ length: characterCount }, (_, index) =>
    Math.min(DESIGN_VIEWS.length, base + (index < extra ? 1 : 0)),
  );
}

/**
 * How many views each shown character actually sends (mirrors `select_reference_views`):
 * its share of the budget, at most the views it has approved.
 */
export function sentViewCounts(
  characters: Pick<CharacterRead, "designs">[],
  budget: number = CHARACTER_REFERENCE_BUDGET,
): number[] {
  return referenceViewCounts(characters.length, budget).map((count, index) =>
    Math.min(count, approvedViewCount(characters[index])),
  );
}
