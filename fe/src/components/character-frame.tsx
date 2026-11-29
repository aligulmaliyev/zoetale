"use client";

import Link from "next/link";
import { useId, type ReactNode } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { Button, FOCUS_RING, buttonClasses } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import type { CharacterRead, SeriesRead } from "@/lib/api-client";
import {
  DESIGN_VIEWS,
  activeCharacters,
  archivedCharacters,
  canJoinCast,
  currentDesign,
} from "@/lib/characters";

type ProgressTone = "success" | "accent" | "info" | "danger" | "none";

const DOT_CLASSES: Record<ProgressTone, string> = {
  success: "bg-success",
  accent: "bg-accent",
  info: "bg-info",
  danger: "bg-danger",
  none: "bg-faint",
};

/** A character's state in one dot and a few words: ready; a view generating, failed, or
 * waiting for review; else how many of its views are approved (or that its voice is missing). */
export function characterProgress(
  character: CharacterRead,
  messages: Messages,
): { tone: ProgressTone; text: string } {
  const statuses = DESIGN_VIEWS.map((view) => currentDesign(character, view)?.status);
  const approved = statuses.filter((status) => status === "approved").length;
  const text = character.is_ready
    ? messages.character.ready
    : approved === DESIGN_VIEWS.length && !character.is_voice_valid
      ? messages.character.readiness.noVoice
      : messages.studio.frame.views(approved, DESIGN_VIEWS.length);
  if (character.is_archived) {
    return { tone: "none", text };
  }
  const tone: ProgressTone = statuses.includes("generating")
    ? "info"
    : statuses.includes("failed")
      ? "danger"
      : statuses.includes("pending_approval")
        ? "accent"
        : character.is_ready
          ? "success"
          : "none";
  return { tone, text };
}

/**
 * The characters' frame on wide screens: the series' (or the library's) characters on the
 * left, archived ones apart, and the page beside it (the overview, or one character's studio).
 */
export function CharacterFrame({
  series,
  basePath,
  isLibrary,
  selectedId,
  onNew,
  children,
}: {
  series: SeriesRead;
  basePath: string;
  isLibrary: boolean;
  selectedId: string | null;
  /** On the overview, "New" opens its form in place; elsewhere it links there. */
  onNew?: () => void;
  children: ReactNode;
}) {
  const messages = useMessages();
  const text = messages.studio.frame;
  const archivedId = useId();
  const active = activeCharacters(series);
  const archived = archivedCharacters(series);
  const newLabel = (
    <>
      <span aria-hidden="true">+</span>
      {text.new}
    </>
  );

  function row(character: CharacterRead) {
    const isSelected = character.id === selectedId;
    const progress = characterProgress(character, messages);
    return (
      <li key={character.id}>
        <Link
          href={`${basePath}/${character.id}`}
          aria-current={isSelected ? "page" : undefined}
          className={`flex h-12 items-center gap-3 border-b border-divider px-3 -outline-offset-2 ${FOCUS_RING} ${
            isSelected ? "bg-surface-pressed" : "hover:bg-surface-subtle"
          }`}
        >
          <CharacterAvatar character={character} size="sm" />
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            <span
              className={`truncate text-sm font-medium ${character.is_archived ? "text-muted-strong" : ""}`}
            >
              {character.name}
            </span>
            <span className="flex min-w-0 items-center gap-2 text-2xs text-muted">
              <span
                aria-hidden="true"
                className={`size-1.5 shrink-0 rounded-pill ${DOT_CLASSES[progress.tone]}`}
              />
              <span className="truncate">{progress.text}</span>
            </span>
          </span>
        </Link>
      </li>
    );
  }

  return (
    <div className="workspace-height grid grid-cols-[240px_minmax(0,1fr)]">
      <aside
        aria-label={isLibrary ? text.libraryList : text.seriesList}
        className="flex min-h-0 flex-col border-r border-divider bg-panel"
      >
        <div className="flex h-9 shrink-0 items-center gap-2 border-b border-divider pr-2 pl-3">
          <h2 className="text-xs font-semibold">
            <Link
              href={basePath}
              aria-current={selectedId === null ? "page" : undefined}
              className={`rounded-control hover:underline ${FOCUS_RING}`}
            >
              {messages.characterList.title}
            </Link>
          </h2>
          <span className="timecode text-2xs text-muted">{series.characters.length}</span>
          {onNew ? (
            <Button size="sm" onClick={onNew} className="ml-auto gap-1">
              {newLabel}
            </Button>
          ) : (
            <Link
              href={`${basePath}?add=describe`}
              className={`ml-auto gap-1 ${buttonClasses("secondary", "sm")}`}
            >
              {newLabel}
            </Link>
          )}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {active.length > 0 ? (
            <ul>{active.map(row)}</ul>
          ) : (
            <p className="p-3 text-xs text-muted">{messages.characterList.empty}</p>
          )}
          {archived.length > 0 && (
            <section aria-labelledby={archivedId}>
              <h3 id={archivedId} className="px-3 pt-3 pb-1 text-2xs font-medium text-muted">
                {messages.characterList.archivedTitle(archived.length)}
              </h3>
              <ul>{archived.map(row)}</ul>
            </section>
          )}
        </div>
        {active.length > 0 && (
          <p className="shrink-0 border-t border-divider px-3 py-2 text-2xs text-muted">
            {messages.characterList.readySummary(active.filter(canJoinCast).length, active.length)}
          </p>
        )}
      </aside>
      {children}
    </div>
  );
}
