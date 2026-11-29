"use client";

import { useId, useState } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useAddCastMember, useRemoveCastMember } from "@/hooks/use-episode";
import { useSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectRead } from "@/lib/api-client";
import { MAX_CAST_SIZE, canJoinCast } from "@/lib/characters";

/** An episode's cast: remove a member (409 while it speaks or is shown), add a ready one. */
export function CastManager({ project, isLocked }: { project: ProjectRead; isLocked: boolean }) {
  const messages = useMessages();
  const selectId = useId();
  const series = useSeries(project.series_id);
  const addMember = useAddCastMember(project.id);
  const removeMember = useRemoveCastMember(project.id);
  const [choice, setChoice] = useState("");
  const castIds = new Set(project.cast.map((character) => character.id));
  const candidates = (series.data?.characters ?? []).filter(
    (character) => canJoinCast(character) && !castIds.has(character.id),
  );
  const isFull = project.cast.length >= MAX_CAST_SIZE;
  const error = addMember.error ?? removeMember.error;

  return (
    <section className="flex flex-col gap-3 border-y border-border py-5">
      <div>
        <h3 className="text-base font-semibold">{messages.cast.title}</h3>
        <p className="text-sm text-muted-strong">{messages.cast.intro}</p>
      </div>
      <ul className="flex flex-wrap gap-2">
        {project.cast.map((character) => (
          <li
            key={character.id}
            className="inline-flex items-center gap-2 rounded-pill bg-surface-subtle py-1 pr-1 pl-1 text-sm font-medium"
          >
            <CharacterAvatar character={character} size="sm" />
            {character.name}
            <button
              type="button"
              onClick={() => removeMember.mutate(character.id)}
              disabled={isLocked || removeMember.isPending || project.cast.length <= 1}
              aria-label={messages.cast.remove(character.name)}
              title={messages.cast.remove(character.name)}
              className="flex size-7 items-center justify-center rounded-pill hover:bg-surface-subtle hover:text-foreground focus-visible:outline-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-40"
            >
              <svg aria-hidden="true" viewBox="0 0 20 20" className="size-3.5" fill="currentColor">
                <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
              </svg>
            </button>
          </li>
        ))}
      </ul>
      {!isFull && candidates.length > 0 && (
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
            {messages.cast.addLabel}
          </label>
          <select
            id={selectId}
            value={choice}
            onChange={(event) => setChoice(event.target.value)}
            disabled={isLocked || addMember.isPending}
            className="h-8 min-w-0 rounded-control border border-border bg-surface px-2 text-sm text-foreground focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40"
          >
            <option value="">{messages.cast.choose}</option>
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
            {messages.cast.add}
          </Button>
        </form>
      )}
      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            addMember.reset();
            removeMember.reset();
          }}
        />
      )}
    </section>
  );
}
