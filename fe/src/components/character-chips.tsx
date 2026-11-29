"use client";

import { CharacterAvatar } from "@/components/character-avatar";
import { FOCUS_RING } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import { sentViewCounts, type ShownCharacter } from "@/lib/characters";

interface CharacterChipsProps {
  /** The characters to show, in order (e.g. a scene's `character_ids` resolved in the cast). */
  characters: ShownCharacter[];
  /** Show how many reference views each one sends with the scene image. */
  showReferenceCounts?: boolean;
}

/** Small avatar + name chips, e.g. the characters shown in a scene. */
export function CharacterChips({ characters, showReferenceCounts = false }: CharacterChipsProps) {
  const messages = useMessages();
  if (characters.length === 0) {
    return <p className="text-xs text-muted">{messages.episodeStoryboard.noCharacters}</p>;
  }
  const counts = sentViewCounts(characters);
  return (
    <ul className="flex flex-wrap gap-2">
      {characters.map((character, index) => (
        <li
          key={character.id}
          title={
            showReferenceCounts
              ? messages.episodeStoryboard.referenceCount(counts[index])
              : undefined
          }
          className={`inline-flex items-center gap-2 rounded-pill py-0.5 pr-3 pl-0.5 text-xs font-medium ring-1 ring-inset ${
            showReferenceCounts && counts[index] === 0
              ? "bg-accent-surface text-accent-strong ring-accent/30"
              : "bg-surface-subtle text-muted-strong ring-border/20"
          }`}
        >
          <CharacterAvatar character={character} size="xs" />
          {character.name}
          {showReferenceCounts && (
            <span className="text-muted tabular-nums">
              <span aria-hidden="true">×</span>
              <span className="sr-only">, </span>
              {counts[index]}
              <span className="sr-only">
                {" "}
                {messages.episodeStoryboard.referenceCount(counts[index])}
              </span>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

interface CharacterTogglesProps {
  cast: ShownCharacter[];
  /** In order: the first ones are the most important. */
  selectedIds: string[];
  isDisabled: boolean;
  onChange: (selectedIds: string[]) => void;
}

/** Toggle which cast members a scene's image shows; a newly shown one goes last. */
export function CharacterToggles({
  cast,
  selectedIds,
  isDisabled,
  onChange,
}: CharacterTogglesProps) {
  const messages = useMessages();
  return (
    <ul className="flex flex-wrap gap-2">
      {cast.map((character) => {
        const position = selectedIds.indexOf(character.id);
        const isShown = position !== -1;
        return (
          <li key={character.id}>
            <button
              type="button"
              aria-pressed={isShown}
              aria-label={messages.episodeScript.toggleCharacter(character.name, isShown)}
              disabled={isDisabled}
              onClick={() =>
                onChange(
                  isShown
                    ? selectedIds.filter((id) => id !== character.id)
                    : [...selectedIds, character.id],
                )
              }
              className={`inline-flex h-8 items-center gap-2 rounded-pill py-0.5 pr-3 pl-1 text-xs font-medium ring-1 transition-colors ring-inset disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS_RING} ${
                isShown
                  ? "bg-primary text-primary-foreground ring-focus hover:bg-primary-hover"
                  : "bg-surface text-muted-strong ring-border hover:bg-surface-subtle"
              }`}
            >
              <span className={isShown ? "" : "opacity-60 grayscale"}>
                <CharacterAvatar character={character} size="xs" />
              </span>
              {character.name}
              {isShown && (
                <span className="rounded-pill bg-primary-foreground/25 px-1 tabular-nums">
                  {position + 1}
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
