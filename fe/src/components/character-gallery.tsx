"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { PhotoCharacterForm } from "@/components/character-photos";
import { AddFromLibraryForm } from "@/components/library-picker";
import { ReadinessIssues, ReadyBadge } from "@/components/ready-badge";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { SharedVoiceWarning } from "@/components/shared-voice-warning";
import { StageLoadError } from "@/components/stage-layout";
import { WORKSPACE_MEDIA_QUERY } from "@/components/stage-workspace";
import { VoiceReplacementNotice, replacedVoices } from "@/components/voice-replacement-notice";
import { ErrorAlert } from "@/components/ui/alert";
import { EmptyState } from "@/components/ui/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { MediaImage } from "@/components/ui/media-image";
import {
  useAddCharacter,
  useDraftCharacter,
  useSeries,
  useVoiceReplacements,
} from "@/hooks/use-series";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useVoiceNames } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, SeriesRead } from "@/lib/api-client";
import {
  DESIGN_VIEWS,
  activeCharacters,
  archivedCharacters,
  canJoinCast,
  currentDesign,
  type AddMode,
} from "@/lib/characters";
import { routes } from "@/lib/routes";

/** Mirrors `MAX_CHARACTERS_PER_SERIES` (backend). */
export const MAX_CHARACTERS = 12;

/** M29: the gallery of the user's character library instead of a series' characters. */
interface LibraryMode {
  maxCharacters: number;
}

export function CharacterGallery({
  seriesId,
  library,
  initialAdding = null,
}: {
  seriesId: string;
  library?: LibraryMode;
  /** A form to open at once (`?add=` from the frame's "New" on another page). */
  initialAdding?: AddMode | null;
}) {
  const series = useSeries(seriesId);
  if (series.isPending) {
    return (
      <div aria-hidden="true" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:p-4">
        {[0, 1, 2].map((index) => (
          <Card key={index} className="h-40 animate-pulse" />
        ))}
      </div>
    );
  }
  if (series.error) {
    return (
      <div className="lg:p-4">
        <StageLoadError error={series.error} onRetry={() => void series.refetch()} />
      </div>
    );
  }
  return <Gallery series={series.data} library={library} initialAdding={initialAdding} />;
}

function Gallery({
  series,
  library,
  initialAdding,
}: {
  series: SeriesRead;
  library?: LibraryMode;
  initialAdding: AddMode | null;
}) {
  const messages = useMessages();
  const voiceReplacements = useVoiceReplacements({ seriesId: series.id });
  const voiceName = useVoiceNames(series.language, [
    ...series.characters.map((character) => character.voice_name),
    ...replacedVoices(voiceReplacements.replacements),
  ]);
  const [adding, setAdding] = useState<AddMode | null>(() =>
    initialAdding === "library" && library ? null : initialAdding,
  );
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const isAdding = adding !== null;
  const active = activeCharacters(series);
  const archived = archivedCharacters(series);
  const readyCount = active.filter(canJoinCast).length;
  const maxCharacters = library?.maxCharacters ?? MAX_CHARACTERS;
  const isFull = series.characters.length >= maxCharacters;
  const limitText = library
    ? messages.library.limit(maxCharacters)
    : messages.characterList.limit(maxCharacters);
  const basePath = library ? routes.characters : routes.series(series.id).characters;

  const content = (
    <div className="flex flex-col gap-6">
      <VoiceReplacementNotice
        replacements={voiceReplacements.replacements}
        isDismissing={voiceReplacements.isDismissing}
        dismissError={voiceReplacements.dismissError}
        onDismiss={voiceReplacements.dismiss}
        voiceName={voiceName}
      />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          {!library && (
            <>
              <h2 className="text-xl font-semibold tracking-tight">
                {messages.characterList.title}
              </h2>
              <p className="mt-1 max-w-2xl text-sm text-muted-strong">
                {messages.characterList.intro}
              </p>
            </>
          )}
          {active.length > 0 && (
            <p className="mt-2 text-sm font-medium">
              {messages.characterList.readySummary(readyCount, active.length)}
            </p>
          )}
        </div>
        {!isAdding && (
          <div className="flex shrink-0 flex-wrap gap-2 self-start">
            {!library && (
              <Button onClick={() => setAdding("library")} disabled={isFull}>
                {messages.library.addFromLibrary}
              </Button>
            )}
            <Button
              onClick={() => setAdding("photos")}
              disabled={isFull}
              title={isFull ? limitText : undefined}
            >
              {messages.photos.fromPhotos}
            </Button>
            <Button
              variant="primary"
              onClick={() => setAdding("describe")}
              disabled={isFull}
              title={isFull ? limitText : undefined}
            >
              <span aria-hidden="true">+</span>
              {messages.characterList.add}
            </Button>
          </div>
        )}
      </div>
      {isFull && <p className="text-sm text-muted">{limitText}</p>}

      {adding === "describe" && (
        <AddCharacterForm
          seriesId={series.id}
          basePath={basePath}
          isLibrary={library !== undefined}
          onCancel={() => setAdding(null)}
        />
      )}
      {adding === "photos" && (
        <PhotoCharacterForm
          seriesId={series.id}
          basePath={basePath}
          onCancel={() => setAdding(null)}
        />
      )}
      {adding === "library" && (
        <AddFromLibraryForm seriesId={series.id} onCancel={() => setAdding(null)} />
      )}

      {active.length === 0 && !isAdding ? (
        <EmptyState
          hasZoe
          body={messages.characterList.empty}
          action={
            <Button variant="primary" onClick={() => setAdding("describe")}>
              {messages.characterList.add}
            </Button>
          }
        />
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {active.map((character) => (
            <li key={character.id} className="flex">
              <CharacterCard basePath={basePath} character={character} voiceName={voiceName} />
            </li>
          ))}
        </ul>
      )}

      {archived.length > 0 && (
        <details className="group flex flex-col gap-3">
          <summary
            className={`flex cursor-pointer list-none items-center gap-2 self-start rounded-control text-sm font-medium text-muted-strong ${FOCUS_RING}`}
          >
            <span aria-hidden="true" className="transition-transform group-open:rotate-90">
              ›
            </span>
            {messages.characterList.archivedTitle(archived.length)}
          </summary>
          <p className="mt-2 text-xs text-muted">{messages.characterList.archivedHint}</p>
          <ul className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {archived.map((character) => (
              <li key={character.id} className="flex">
                <CharacterCard basePath={basePath} character={character} voiceName={voiceName} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );

  // M36: the gallery is the grid alone (the studio keeps its list of characters).
  return isWide ? <div className="min-h-0 flex-1 overflow-y-auto p-4">{content}</div> : content;
}

function CharacterCard({
  basePath,
  character,
  voiceName,
}: {
  basePath: string;
  character: CharacterRead;
  voiceName: (voiceId: string) => string;
}) {
  const messages = useMessages();
  return (
    <Card
      className={`relative flex flex-1 flex-col gap-3 p-4 transition-shadow focus-within:shadow-mid hover:shadow-mid ${
        character.is_archived ? "opacity-75" : ""
      }`}
    >
      <div className="flex items-center gap-3">
        <CharacterAvatar character={character} size="lg" />
        <div className="flex min-w-0 flex-1 flex-col items-start gap-1">
          <h3 className="max-w-full truncate font-semibold">
            <Link
              href={`${basePath}/${character.id}`}
              aria-label={messages.characterList.open(character.name)}
              className={`rounded-control after:absolute after:inset-0 after:rounded-card ${FOCUS_RING}`}
            >
              {character.name}
            </Link>
          </h3>
          <div className="flex flex-wrap gap-2">
            {character.is_archived ? (
              <Badge tone="neutral">{messages.character.archived}</Badge>
            ) : (
              <ReadyBadge character={character} />
            )}
            {character.library_character_id && (
              <Badge tone="neutral">{messages.library.fromLibrary}</Badge>
            )}
          </div>
        </div>
      </div>
      <ul className="grid grid-cols-4 gap-2" aria-hidden="true">
        {DESIGN_VIEWS.map((view) => {
          const design = currentDesign(character, view);
          return (
            <li
              key={view}
              className="relative aspect-square overflow-hidden rounded-control bg-surface-subtle"
            >
              {design?.file_url ? (
                <MediaImage
                  fileUrl={design.file_url}
                  alt=""
                  sizes="64px"
                  isThumbnail
                  isEager
                  className={`size-full object-cover ${design.status === "approved" ? "" : "opacity-50"}`}
                />
              ) : null}
              <span
                className={`absolute right-1 bottom-1 size-2 rounded-pill ring-2 ring-surface ${
                  design?.status === "approved"
                    ? "bg-success"
                    : design?.status === "pending_approval"
                      ? "bg-accent"
                      : design?.status === "generating"
                        ? "animate-pulse bg-info"
                        : design?.status === "failed"
                          ? "bg-danger"
                          : "bg-border-strong"
                }`}
              />
            </li>
          );
        })}
      </ul>
      {!character.is_ready && !character.is_archived && <ReadinessIssues character={character} />}
      <p className="mt-auto truncate font-mono text-xs text-muted">
        {voiceName(character.voice_name)}
      </p>
      <SharedVoiceWarning character={character} isCompact />
    </Card>
  );
}

function AddCharacterForm({
  seriesId,
  basePath,
  isLibrary,
  onCancel,
}: {
  seriesId: string;
  basePath: string;
  isLibrary: boolean;
  onCancel: () => void;
}) {
  const messages = useMessages();
  const router = useRouter();
  const headingId = useId();
  const addCharacter = useAddCharacter(seriesId);
  const draftCharacter = useDraftCharacter(seriesId);
  const [phrase, setPhrase] = useState("");
  const [phraseError, setPhraseError] = useState<string | null>(null);
  const [isFilled, setIsFilled] = useState(false);
  const [name, setName] = useState("");
  const [look, setLook] = useState("");
  const [personality, setPersonality] = useState("");
  const [voiceStyle, setVoiceStyle] = useState("");
  const [stylePrompt, setStylePrompt] = useState("");
  const [errors, setErrors] = useState<{ name?: string; look?: string }>({});
  const fields = messages.characterFields;
  const draftText = messages.characterDraft;
  const isBusy = addCharacter.isPending || draftCharacter.isPending;

  function handleDraft() {
    if (phrase.trim() === "") {
      setPhraseError(draftText.phraseRequired);
      return;
    }
    setPhraseError(null);
    setIsFilled(false);
    draftCharacter.mutate(phrase.trim(), {
      onSuccess: (draft) => {
        setName(draft.name);
        setLook(draft.visual_description);
        setPersonality(draft.personality);
        setVoiceStyle(draft.voice_style);
        setErrors({});
        setIsFilled(true);
      },
    });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors: { name?: string; look?: string } = {};
    if (name.trim() === "") {
      nextErrors.name = fields.nameRequired;
    } else if (name.trim().toLowerCase() === "narrator") {
      nextErrors.name = fields.narratorReserved;
    }
    if (look.trim() === "") {
      nextErrors.look = fields.lookRequired;
    }
    setErrors(nextErrors);
    if (nextErrors.name || nextErrors.look) {
      return;
    }
    addCharacter.mutate(
      {
        name: name.trim(),
        visual_description: look.trim(),
        personality: personality.trim(),
        voice_style: voiceStyle.trim(),
        ...(isLibrary ? { style_prompt: stylePrompt.trim() } : {}),
      },
      { onSuccess: (character) => router.push(`${basePath}/${character.id}`) },
    );
  }

  return (
    <section className="border-y border-border py-5">
      <form
        onSubmit={handleSubmit}
        noValidate
        aria-labelledby={headingId}
        className="flex flex-col gap-4"
      >
        <h3 id={headingId} className="text-base font-semibold">
          {messages.characterList.addTitle}
        </h3>
        <div className="flex flex-col gap-2 rounded-control bg-surface-subtle p-3">
          <Field label={draftText.label} hint={draftText.hint} error={phraseError ?? undefined}>
            {(props) => (
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  {...props}
                  value={phrase}
                  onChange={(event) => setPhrase(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      handleDraft();
                    }
                  }}
                  maxLength={100}
                  placeholder={draftText.placeholder}
                  disabled={isBusy}
                  className={`${INPUT_CLASSES} sm:max-w-sm`}
                  autoComplete="off"
                />
                <Button
                  onClick={handleDraft}
                  isLoading={draftCharacter.isPending}
                  disabled={isBusy}
                >
                  {draftCharacter.isPending ? draftText.drafting : draftText.draft}
                </Button>
              </div>
            )}
          </Field>
          {draftCharacter.error && (
            <ErrorAlert error={draftCharacter.error} onDismiss={() => draftCharacter.reset()} />
          )}
          {isFilled && (
            <p role="status" className="text-xs text-success-strong">
              {draftText.filled}
            </p>
          )}
        </div>
        <Field label={fields.name} error={errors.name}>
          {(props) => (
            <input
              {...props}
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={60}
              className={`${INPUT_CLASSES} sm:max-w-sm`}
              autoComplete="off"
            />
          )}
        </Field>
        <Field
          label={fields.visualDescription}
          hint={fields.visualDescriptionHint}
          error={errors.look}
        >
          {(props) => (
            <textarea
              {...props}
              value={look}
              onChange={(event) => setLook(event.target.value)}
              maxLength={2000}
              rows={3}
              className={`${TEXTAREA_CLASSES} min-h-20`}
            />
          )}
        </Field>
        {isLibrary && (
          <Field label={messages.library.stylePrompt} hint={messages.library.stylePromptHint}>
            {(props) => (
              <textarea
                {...props}
                value={stylePrompt}
                onChange={(event) => setStylePrompt(event.target.value)}
                maxLength={2000}
                rows={2}
                className={`${TEXTAREA_CLASSES} min-h-16`}
              />
            )}
          </Field>
        )}
        <Field label={fields.personality} hint={fields.personalityHint}>
          {(props) => (
            <textarea
              {...props}
              value={personality}
              onChange={(event) => setPersonality(event.target.value)}
              maxLength={2000}
              rows={2}
              className={`${TEXTAREA_CLASSES} min-h-16`}
            />
          )}
        </Field>
        <Field label={fields.voiceStyle} hint={fields.voiceStyleHint}>
          {(props) => (
            <input
              {...props}
              value={voiceStyle}
              onChange={(event) => setVoiceStyle(event.target.value)}
              maxLength={500}
              className={`${INPUT_CLASSES} sm:max-w-md`}
              autoComplete="off"
            />
          )}
        </Field>
        {addCharacter.error && <ErrorAlert error={addCharacter.error} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onCancel} disabled={isBusy}>
            {messages.common.cancel}
          </Button>
          <Button
            type="submit"
            variant="primary"
            isLoading={addCharacter.isPending}
            disabled={draftCharacter.isPending}
          >
            {addCharacter.isPending ? messages.characterList.adding : messages.characterList.add}
          </Button>
        </div>
      </form>
    </section>
  );
}
