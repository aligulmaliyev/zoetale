"use client";

import { useId } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { ReadinessIssues } from "@/components/ready-badge";
import { FOCUS_RING } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead } from "@/lib/api-client";
import { MAX_CAST_SIZE } from "@/lib/characters";

interface CastPickerProps {
  characters: CharacterRead[];
  /** The chosen cast, in order. */
  selectedIds: string[];
  onChange: (selectedIds: string[]) => void;
  isDisabled?: boolean;
  error?: string;
  max?: number;
}

/**
 * Choose an episode's cast. Every character of the series is listed: ready ones can be picked,
 * not-ready ones are shown disabled with the reason, archived ones sit in a collapsed section.
 */
export function CastPicker({
  characters,
  selectedIds,
  onChange,
  isDisabled = false,
  error,
  max = MAX_CAST_SIZE,
}: CastPickerProps) {
  const messages = useMessages();
  const hintId = useId();
  const errorId = useId();
  const active = characters.filter((character) => !character.is_archived);
  const ready = active.filter((character) => character.is_ready);
  const notReady = active.filter((character) => !character.is_ready);
  const archived = characters.filter((character) => character.is_archived);
  const isFull = selectedIds.length >= max;

  function toggle(characterId: string) {
    onChange(
      selectedIds.includes(characterId)
        ? selectedIds.filter((id) => id !== characterId)
        : [...selectedIds, characterId],
    );
  }

  return (
    <fieldset
      className="flex flex-col gap-3"
      aria-describedby={[hintId, error ? errorId : null].filter(Boolean).join(" ")}
      aria-invalid={error ? true : undefined}
    >
      <legend className="text-sm font-medium">{messages.castPicker.legend}</legend>
      <div
        id={hintId}
        className="-mt-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-xs text-muted"
      >
        <p>{messages.castPicker.hint(max)}</p>
        <p aria-live="polite" className="font-medium text-muted-strong">
          {messages.castPicker.selectedCount(selectedIds.length, max)}
          {isFull && ` · ${messages.castPicker.full(max)}`}
        </p>
      </div>

      {characters.length === 0 && <p className="text-sm text-muted">{messages.castPicker.none}</p>}

      {ready.length > 0 && (
        <ul className="grid gap-2 sm:grid-cols-2">
          {ready.map((character) => {
            const position = selectedIds.indexOf(character.id);
            const isSelected = position !== -1;
            return (
              <li key={character.id}>
                <label
                  className={`flex cursor-pointer items-center gap-3 rounded-control border border-border p-3 transition-colors has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60 ${
                    isSelected
                      ? "border-focus bg-surface-subtle"
                      : "border-border hover:bg-surface-subtle"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={isSelected}
                    onChange={() => toggle(character.id)}
                    disabled={isDisabled || (!isSelected && isFull)}
                    className="size-4 shrink-0 accent-accent"
                  />
                  <CharacterAvatar character={character} size="md" />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-sm font-medium">{character.name}</span>
                    {character.personality && (
                      <span className="truncate text-xs text-muted">{character.personality}</span>
                    )}
                  </span>
                  {isSelected && (
                    <span className="shrink-0 rounded-pill bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground tabular-nums">
                      {messages.castPicker.position(position + 1)}
                    </span>
                  )}
                </label>
              </li>
            );
          })}
        </ul>
      )}

      {notReady.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold text-muted-strong">
            {messages.castPicker.notReadyTitle}
          </h3>
          <ul className="grid gap-2 sm:grid-cols-2">
            {notReady.map((character) => (
              <li key={character.id}>
                <UnavailableOption character={character} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {archived.length > 0 && (
        <details className="group rounded-control border border-border">
          <summary
            className={`flex cursor-pointer list-none items-center gap-2 rounded-control px-3 py-2 text-sm font-medium text-muted-strong ${FOCUS_RING}`}
          >
            <span aria-hidden="true" className="transition-transform group-open:rotate-90">
              ›
            </span>
            {messages.castPicker.archivedTitle(archived.length)}
          </summary>
          <div className="flex flex-col gap-2 px-3 pb-3">
            <p className="text-xs text-muted">{messages.castPicker.archivedHint}</p>
            <ul className="grid gap-2 sm:grid-cols-2">
              {archived.map((character) => (
                <li key={character.id}>
                  <UnavailableOption character={character} />
                </li>
              ))}
            </ul>
          </div>
        </details>
      )}

      {error && (
        <p id={errorId} className="text-xs font-medium text-danger-strong">
          {error}
        </p>
      )}
    </fieldset>
  );
}

/** A character that can't be cast: a disabled checkbox with the reason next to it. */
function UnavailableOption({ character }: { character: CharacterRead }) {
  const messages = useMessages();
  const reasonId = useId();
  return (
    <label className="flex cursor-not-allowed items-start gap-3 rounded-control border border-border border-dashed p-3">
      <input
        type="checkbox"
        checked={false}
        disabled
        aria-describedby={reasonId}
        className="mt-3 size-4 shrink-0"
        onChange={() => undefined}
      />
      <span className="opacity-60 grayscale">
        <CharacterAvatar character={character} size="md" />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="truncate text-sm font-medium text-muted-strong">{character.name}</span>
        <span id={reasonId}>
          {character.is_archived ? (
            <span className="text-xs text-muted">{messages.character.archived}</span>
          ) : (
            <ReadinessIssues character={character} />
          )}
        </span>
      </span>
    </label>
  );
}
