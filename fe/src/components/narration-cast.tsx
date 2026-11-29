"use client";

import Link from "next/link";
import { useId, useState } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { CharacterToggles } from "@/components/character-chips";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, FOCUS_RING, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  useAddCastMember,
  useRemoveCastMember,
  useReplaceCastMember,
  useSetCastLook,
  useSetSceneCharacters,
} from "@/hooks/use-episode";
import { useLibrary } from "@/hooks/use-library";
import { useMessages } from "@/i18n/locale-provider";
import type {
  CastLook,
  CharacterRead,
  InvalidationRead,
  ProjectRead,
  SceneRead,
} from "@/lib/api-client";
import { MAX_NARRATION_CAST, narrationCastIssue } from "@/lib/characters";
import { sendsImageToDraft } from "@/lib/version-reuse";
import { routes } from "@/lib/routes";

/** The signed-in user's library characters, active ones first (M34). */
export function useLibraryCharacters(): { characters: CharacterRead[]; isPending: boolean } {
  const library = useLibrary();
  const characters = library.data?.series?.characters ?? [];
  return {
    characters: [...characters].sort(
      (left, right) => Number(left.is_archived) - Number(right.is_archived),
    ),
    isPending: library.isPending,
  };
}

function OpenLibraryLink() {
  const messages = useMessages();
  return (
    <Link href={routes.characters} className={INLINE_LINK_CLASSES}>
      {messages.narrationCast.openLibrary}
    </Link>
  );
}

interface NarrationCastPickerProps {
  characters: CharacterRead[];
  isPending: boolean;
  value: string[];
  isDisabled: boolean;
  onChange: (characterIds: string[]) => void;
}

/** The new-project form's "Characters": library characters this video may show (M34). */
export function NarrationCastPicker({
  characters,
  isPending,
  value,
  isDisabled,
  onChange,
}: NarrationCastPickerProps) {
  const messages = useMessages();
  const text = messages.narrationCast;
  const hintId = useId();
  const isFull = value.length >= MAX_NARRATION_CAST;
  return (
    <fieldset className="flex flex-col gap-2" aria-describedby={hintId}>
      <legend className="mb-2 text-sm font-medium">{text.title}</legend>
      <p id={hintId} className="text-xs text-muted">
        {text.formHint(MAX_NARRATION_CAST)}
      </p>
      {isPending ? null : characters.length === 0 ? (
        <p className="text-sm text-muted-strong">
          {text.emptyLibrary} <OpenLibraryLink />
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {characters.map((character) => {
            const issue = narrationCastIssue(character);
            const isPicked = value.includes(character.id);
            const isBlocked = issue !== null || (isFull && !isPicked);
            return (
              <li key={character.id}>
                <button
                  type="button"
                  aria-pressed={isPicked}
                  aria-label={text.pick(character.name, isPicked)}
                  disabled={isDisabled || (isBlocked && !isPicked)}
                  onClick={() =>
                    onChange(
                      isPicked
                        ? value.filter((id) => id !== character.id)
                        : [...value, character.id],
                    )
                  }
                  className={`inline-flex min-h-control items-center gap-2 rounded-pill py-1 pr-3 pl-1 text-sm ring-1 transition-colors ring-inset disabled:cursor-not-allowed disabled:opacity-60 ${FOCUS_RING} ${
                    isPicked
                      ? "bg-primary text-primary-foreground ring-focus hover:bg-primary-hover"
                      : "bg-surface text-foreground ring-border hover:bg-surface-subtle"
                  }`}
                >
                  <CharacterAvatar character={character} size="sm" />
                  <span className="flex flex-col items-start leading-tight">
                    <span className="font-medium">{character.name}</span>
                    {issue !== null && (
                      <span className="text-2xs text-muted">
                        {issue === "archived" ? text.archived : text.noMain}
                      </span>
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {isFull && <p className="text-xs text-muted">{text.full(MAX_NARRATION_CAST)}</p>}
    </fieldset>
  );
}

/** The Script page's "Characters": a narration project's library cast (M34). */
const LOOKS: CastLook[] = ["project_style", "library"];

/** M34b: the scenes whose finished image a look change sends back to draft. */
function scenesRedrawnFor(project: ProjectRead, characterId: string): number {
  return project.scenes.filter(
    (scene) =>
      scene.character_ids.includes(characterId) &&
      (scene.current_image?.status === "approved" ||
        scene.current_image?.status === "pending_approval"),
  ).length;
}

export function NarrationCastPanel({
  project,
  isLocked,
  onInvalidations,
}: {
  project: ProjectRead;
  isLocked: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}) {
  const messages = useMessages();
  const text = messages.narrationCast;
  const selectId = useId();
  const { characters } = useLibraryCharacters();
  const addMember = useAddCastMember(project.id);
  const removeMember = useRemoveCastMember(project.id);
  const setLook = useSetCastLook(project.id);
  const replaceMember = useReplaceCastMember(project.id);
  const [pendingReplace, setPendingReplace] = useState<{
    characterId: string;
    name: string;
    withId: string;
    withName: string;
    count: number;
  } | null>(null);
  const [choice, setChoice] = useState("");
  const [pendingLook, setPendingLook] = useState<{
    characterId: string;
    look: CastLook;
    count: number;
  } | null>(null);

  function changeLook(characterId: string, look: CastLook) {
    setLook.mutate(
      { characterId, look },
      {
        onSuccess: (result) => onInvalidations(result.invalidations),
        onSettled: () => setPendingLook(null),
      },
    );
  }

  function chooseLook(characterId: string, look: CastLook) {
    const count = scenesRedrawnFor(project, characterId);
    if (count > 0) {
      setPendingLook({ characterId, look, count });
    } else {
      changeLook(characterId, look);
    }
  }

  const castIds = new Set(project.library_cast.map((character) => character.id));
  const candidates = characters.filter(
    (character) => narrationCastIssue(character) === null && !castIds.has(character.id),
  );
  const isFull = project.library_cast.length >= MAX_NARRATION_CAST;
  const error = addMember.error ?? removeMember.error ?? setLook.error ?? replaceMember.error;

  function chooseReplacement(characterId: string, name: string, withId: string) {
    const replacement = candidates.find((character) => character.id === withId);
    if (replacement) {
      setPendingReplace({
        characterId,
        name,
        withId,
        withName: replacement.name,
        count: project.scenes.filter((scene) => scene.character_ids.includes(characterId)).length,
      });
    }
  }

  return (
    <section className="flex flex-col gap-3">
      <div>
        <h3 className="text-sm font-semibold">{text.title}</h3>
        <p className="text-xs text-muted-strong">{text.intro}</p>
      </div>
      {project.library_cast.length === 0 ? (
        <p className="text-xs text-muted">{text.none}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {project.library_cast.map((character) => (
            <li
              key={character.id}
              className="flex flex-wrap items-center gap-x-2 gap-y-2 rounded-card bg-surface-subtle py-1 pr-1 pl-1 text-xs font-medium"
            >
              <CharacterAvatar character={character} size="xs" />
              <span className="min-w-0 flex-1 truncate">{character.name}</span>
              <select
                value={character.look}
                onChange={(event) => chooseLook(character.id, event.target.value as CastLook)}
                disabled={isLocked || setLook.isPending}
                aria-label={text.lookFor(character.name)}
                title={text.lookFor(character.name)}
                className="h-control-sm min-w-0 rounded-control border border-border bg-surface px-2 text-xs text-foreground focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:opacity-60"
              >
                {LOOKS.map((look) => (
                  <option key={look} value={look}>
                    {text.looks[look]}
                  </option>
                ))}
              </select>
              {candidates.length > 0 && (
                <select
                  value=""
                  onChange={(event) =>
                    chooseReplacement(character.id, character.name, event.target.value)
                  }
                  disabled={isLocked || replaceMember.isPending}
                  aria-label={text.replaceFor(character.name)}
                  title={text.replaceFor(character.name)}
                  className="h-control-sm min-w-0 rounded-control border border-border bg-surface px-2 text-xs text-foreground focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:opacity-60"
                >
                  <option value="">{text.replaceWith}</option>
                  {candidates.map((candidate) => (
                    <option key={candidate.id} value={candidate.id}>
                      {candidate.name}
                    </option>
                  ))}
                </select>
              )}
              <Button
                size="sm"
                variant="ghost"
                onClick={() => removeMember.mutate(character.id)}
                disabled={isLocked || removeMember.isPending}
                aria-label={text.remove(character.name)}
                title={text.remove(character.name)}
                className="px-2"
              >
                <Icon name="close" className="size-3" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {project.library_cast.length > 0 && <p className="text-xs text-muted">{text.lookHint}</p>}
      <ConfirmDialog
        isOpen={pendingLook !== null}
        title={text.lookConfirmTitle}
        confirmLabel={text.lookConfirm}
        confirmVariant="primary"
        isConfirming={setLook.isPending}
        onConfirm={() => pendingLook && changeLook(pendingLook.characterId, pendingLook.look)}
        onCancel={() => setPendingLook(null)}
      >
        {text.lookConfirmBody(pendingLook?.count ?? 0)}
      </ConfirmDialog>
      <ConfirmDialog
        isOpen={pendingReplace !== null}
        title={text.replaceConfirmTitle(pendingReplace?.name ?? "", pendingReplace?.withName ?? "")}
        confirmLabel={text.replaceConfirm}
        confirmVariant="primary"
        isConfirming={replaceMember.isPending}
        onConfirm={() =>
          pendingReplace &&
          replaceMember.mutate(
            { characterId: pendingReplace.characterId, withId: pendingReplace.withId },
            {
              onSuccess: (result) => onInvalidations(result.invalidations),
              onSettled: () => setPendingReplace(null),
            },
          )
        }
        onCancel={() => setPendingReplace(null)}
      >
        {text.replaceConfirmBody(pendingReplace?.count ?? 0)}
      </ConfirmDialog>
      {isFull ? (
        <p className="text-xs text-muted">{text.full(MAX_NARRATION_CAST)}</p>
      ) : candidates.length > 0 ? (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (choice !== "") {
              addMember.mutate(choice, { onSuccess: () => setChoice("") });
            }
          }}
        >
          <label htmlFor={selectId} className="sr-only">
            {text.addLabel}
          </label>
          <select
            id={selectId}
            value={choice}
            onChange={(event) => setChoice(event.target.value)}
            disabled={isLocked || addMember.isPending}
            className="h-control min-w-0 rounded-control border border-border bg-surface px-2 text-sm text-foreground focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40"
          >
            <option value="">{text.choose}</option>
            {candidates.map((character) => (
              <option key={character.id} value={character.id}>
                {character.name}
              </option>
            ))}
          </select>
          <Button
            type="submit"
            size="sm"
            isLoading={addMember.isPending}
            disabled={isLocked || choice === ""}
          >
            {text.add}
          </Button>
        </form>
      ) : (
        characters.length === 0 && (
          <p className="text-xs text-muted-strong">
            {text.emptyLibrary} <OpenLibraryLink />
          </p>
        )
      )}
      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            addMember.reset();
            removeMember.reset();
            replaceMember.reset();
          }}
        />
      )}
    </section>
  );
}

interface NarrationSceneCharactersProps {
  project: ProjectRead;
  scene: SceneRead;
  isDisabled: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}

/** Which of the project's characters a narration scene's image shows (M34). */
export function NarrationSceneCharacters({
  project,
  scene,
  isDisabled,
  onInvalidations,
}: NarrationSceneCharactersProps) {
  const messages = useMessages();
  const labelId = useId();
  const setCharacters = useSetSceneCharacters(project.id);
  // M36: a change that would send a finished image to draft asks first.
  const [pendingIds, setPendingIds] = useState<string[] | null>(null);
  const sceneNumber = scene.position + 1;

  function apply(characterIds: string[]) {
    setCharacters.mutate(
      { sceneId: scene.id, characterIds },
      { onSuccess: (result) => onInvalidations(result.invalidations) },
    );
  }

  return (
    <div className="flex flex-col gap-2" role="group" aria-labelledby={labelId}>
      <span id={labelId} className="text-xs font-medium text-muted-strong">
        {messages.narrationCast.sceneLabel}
      </span>
      <CharacterToggles
        cast={project.library_cast}
        selectedIds={scene.character_ids}
        isDisabled={isDisabled || setCharacters.isPending}
        onChange={(characterIds) =>
          sendsImageToDraft(scene) ? setPendingIds(characterIds) : apply(characterIds)
        }
      />
      <ConfirmDialog
        isOpen={pendingIds !== null}
        title={messages.sceneImageInputs.confirmTitle(sceneNumber)}
        confirmLabel={messages.sceneImageInputs.confirm}
        isConfirming={setCharacters.isPending}
        onConfirm={() => {
          if (pendingIds !== null) {
            apply(pendingIds);
          }
          setPendingIds(null);
        }}
        onCancel={() => setPendingIds(null)}
      >
        <p>{messages.sceneImageInputs.confirmBody(sceneNumber)}</p>
      </ConfirmDialog>
      {setCharacters.error && (
        <ErrorAlert error={setCharacters.error} onDismiss={() => setCharacters.reset()} />
      )}
    </div>
  );
}
