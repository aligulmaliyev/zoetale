"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { FilePicker } from "@/components/ui/file-picker";
import { MediaImage } from "@/components/ui/media-image";
import {
  useCreateFromPhotos,
  useDeletePhoto,
  useDescribePhotos,
  useMainDesignFromPhoto,
  useUploadPhotos,
} from "@/hooks/use-library";
import { useUpdateCharacter } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type {
  CharacterChangeRead,
  CharacterLikeness,
  CharacterRead,
  JobRead,
} from "@/lib/api-client";
import { lookChangeSendsDesignsToDraft } from "@/lib/characters";

/** Mirrors `MAX_PHOTOS_PER_CHARACTER` (backend). */
export const MAX_PHOTOS = 3;
const PHOTO_TYPES = "image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp";

interface PhotoChoice {
  files: File[];
  hasLikenessConsent: boolean;
}

/** Problems with a choice of photos, or null when it can be uploaded. */
function photoProblem(
  choice: PhotoChoice,
  room: number,
  text: ReturnType<typeof useMessages>["photos"],
): string | null {
  if (choice.files.length === 0) {
    return text.filesRequired;
  }
  if (choice.files.length > room) {
    return room < MAX_PHOTOS ? text.limit : text.tooMany;
  }
  if (!choice.hasLikenessConsent) {
    return text.consentRequired;
  }
  return null;
}

/** The file input, the likeness consent the backend requires on every upload (M52), and what
 * lip-sync can do with a face. */
function PhotoFields({
  choice,
  onChange,
  inputKey,
  isDisabled,
  error,
}: {
  choice: PhotoChoice;
  onChange: (choice: PhotoChoice) => void;
  inputKey: number;
  isDisabled: boolean;
  error: string | null;
}) {
  const text = useMessages().photos;
  return (
    <>
      <Field label={text.files} hint={text.filesHint} error={error ?? undefined}>
        {(props) => (
          <FilePicker
            key={inputKey}
            control={props}
            files={choice.files}
            onChange={(files) => onChange({ ...choice, files })}
            accept={PHOTO_TYPES}
            isMultiple
            isDisabled={isDisabled}
          />
        )}
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={choice.hasLikenessConsent}
          disabled={isDisabled}
          onChange={(event) => onChange({ ...choice, hasLikenessConsent: event.target.checked })}
          className="mt-0.5 size-4 shrink-0 accent-accent"
        />
        <span>{text.consent}</span>
      </label>
      <p className="text-xs text-muted-strong">{text.lipSyncWarning}</p>
    </>
  );
}

const NO_CHOICE: PhotoChoice = { files: [], hasLikenessConsent: false };

const LIKENESSES: CharacterLikeness[] = ["stylised", "realistic_3d", "photoreal"];

/** M37: how a main design drawn from the photos looks; applies to the next main design. */
function LikenessChoice({
  value,
  isDisabled,
  onChange,
}: {
  value: CharacterLikeness;
  isDisabled: boolean;
  onChange: (likeness: CharacterLikeness) => void;
}) {
  const text = useMessages().photos.likeness;
  const groupName = useId();
  const hintId = useId();
  return (
    <fieldset className="flex flex-col gap-2" aria-describedby={hintId}>
      <legend className="mb-2 text-sm font-medium">{text.label}</legend>
      <div className="flex flex-wrap gap-2">
        {LIKENESSES.map((likeness) => (
          <label
            key={likeness}
            className={`flex items-center gap-2 rounded-control border px-3 py-1.5 text-sm has-focus-visible:outline-2 has-focus-visible:outline-focus ${
              likeness === value ? "border-border-strong bg-surface shadow-low" : "border-border"
            } ${isDisabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}
          >
            <input
              type="radio"
              name={groupName}
              value={likeness}
              checked={likeness === value}
              disabled={isDisabled}
              onChange={() => onChange(likeness)}
              className="size-4 shrink-0 accent-foreground"
            />
            {text.options[likeness]}
          </label>
        ))}
      </div>
      <p id={hintId} className="text-xs text-muted">
        {text.hint}
      </p>
    </fieldset>
  );
}

/** A new character from 1 to 3 photos; opens its studio once created. */
export function PhotoCharacterForm({
  seriesId,
  basePath,
  onCancel,
}: {
  seriesId: string;
  basePath: string;
  onCancel: () => void;
}) {
  const messages = useMessages();
  const text = messages.photos;
  const router = useRouter();
  const headingId = useId();
  const create = useCreateFromPhotos(seriesId);
  const [name, setName] = useState("");
  const [choice, setChoice] = useState<PhotoChoice>(NO_CHOICE);
  const [errors, setErrors] = useState<{ name?: string; photos?: string }>({});

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = {
      name: name.trim() === "" ? messages.characterFields.nameRequired : undefined,
      photos: photoProblem(choice, MAX_PHOTOS, text) ?? undefined,
    };
    setErrors(nextErrors);
    if (nextErrors.name || nextErrors.photos) {
      return;
    }
    create.mutate(
      {
        name: name.trim(),
        upload: { files: choice.files, hasLikenessConsent: choice.hasLikenessConsent },
      },
      { onSuccess: (result) => router.push(`${basePath}/${result.character.id}`) },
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
        <div>
          <h3 id={headingId} className="text-base font-semibold">
            {text.fromPhotosTitle}
          </h3>
          <p className="mt-1 max-w-2xl text-sm text-muted-strong">{text.fromPhotosIntro}</p>
        </div>
        <Field label={messages.characterFields.name} error={errors.name}>
          {(props) => (
            <input
              {...props}
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={60}
              disabled={create.isPending}
              className={`${INPUT_CLASSES} sm:max-w-sm`}
              autoComplete="off"
            />
          )}
        </Field>
        <PhotoFields
          choice={choice}
          onChange={setChoice}
          inputKey={0}
          isDisabled={create.isPending}
          error={errors.photos ?? null}
        />
        {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onCancel} disabled={create.isPending}>
            {messages.common.cancel}
          </Button>
          <Button type="submit" variant="primary" isLoading={create.isPending}>
            {create.isPending ? text.creating : text.create}
          </Button>
        </div>
      </form>
    </section>
  );
}

/**
 * A character's photos in its studio: thumbnails, add or delete, "Describe again" with a
 * suggestion to apply, and "Use as main design" (the photo as it is).
 */
export function CharacterPhotosPanel({
  seriesId,
  character,
  activeJobs,
  isDisabled,
  onChanged,
}: {
  seriesId: string;
  character: CharacterRead;
  activeJobs: JobRead[];
  isDisabled: boolean;
  onChanged: (result: CharacterChangeRead) => void;
}) {
  const messages = useMessages();
  const text = messages.photos;
  const upload = useUploadPhotos(seriesId);
  const remove = useDeletePhoto(seriesId);
  const describe = useDescribePhotos(seriesId);
  const asIs = useMainDesignFromPhoto(seriesId);
  const update = useUpdateCharacter(seriesId);
  const [choice, setChoice] = useState<PhotoChoice>(NO_CHOICE);
  const [inputKey, setInputKey] = useState(0);
  const [isAdding, setIsAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isConfirmingLook, setIsConfirmingLook] = useState(false);
  const photos = character.photos;
  const room = MAX_PHOTOS - photos.length;
  const isDescribing =
    describe.isPending ||
    activeJobs.some(
      (job) => job.job_type === "describe_character_photos" && job.target_id === character.id,
    );
  const suggestion = describe.data;
  const isBusy = isDisabled || upload.isPending || remove.isPending || asIs.isPending;

  function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = photoProblem(choice, room, text);
    setError(problem);
    if (problem) {
      return;
    }
    upload.mutate(
      {
        characterId: character.id,
        upload: { files: choice.files, hasLikenessConsent: choice.hasLikenessConsent },
      },
      {
        onSuccess: () => {
          setChoice(NO_CHOICE);
          setInputKey((key) => key + 1);
          setIsAdding(false);
        },
      },
    );
  }

  function applySuggestion() {
    if (!suggestion) {
      return;
    }
    if (lookChangeSendsDesignsToDraft(character)) {
      setIsConfirmingLook(true);
      return;
    }
    saveSuggestion();
  }

  function saveSuggestion() {
    if (!suggestion) {
      return;
    }
    update.mutate(
      {
        characterId: character.id,
        changes: {
          visual_description: suggestion.visual_description,
          personality: suggestion.personality,
        },
      },
      {
        onSuccess: (result) => {
          describe.reset();
          onChanged(result);
        },
        onSettled: () => setIsConfirmingLook(false),
      },
    );
  }

  return (
    <section aria-labelledby="character-photos-heading" className="@container flex flex-col gap-3">
      <div className="flex flex-col gap-2 @md:flex-row @md:items-start @md:justify-between">
        <div>
          <h4 id="character-photos-heading" className="text-sm font-semibold">
            {text.title}
          </h4>
          {photos.length > 0 && (
            <p className="mt-1 max-w-2xl text-xs text-muted-strong">{text.intro}</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {photos.length > 0 && (
            <Button
              size="sm"
              onClick={() => describe.mutate(character.id)}
              isLoading={isDescribing}
              disabled={isBusy || isDescribing}
            >
              {isDescribing ? text.describing : text.describe}
            </Button>
          )}
          {room > 0 && !isAdding && (
            <Button size="sm" onClick={() => setIsAdding(true)} disabled={isBusy}>
              {text.add}
            </Button>
          )}
        </div>
      </div>

      {photos.length > 0 && (
        <ul className="grid max-w-xl grid-cols-2 gap-3 @md:grid-cols-3">
          {photos.map((photo) => (
            <li key={photo.id} className="flex flex-col gap-2">
              <div className="aspect-square overflow-hidden rounded-control bg-surface-subtle">
                <MediaImage
                  fileUrl={photo.file_url}
                  alt={text.alt(character.name, photo.position + 1)}
                  sizes="200px"
                  className="size-full object-cover"
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  onClick={() => asIs.mutate({ characterId: character.id, photoId: photo.id })}
                  disabled={isBusy}
                  title={text.useAsIsHint}
                >
                  {text.useAsIs}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => remove.mutate({ characterId: character.id, photoId: photo.id })}
                  disabled={isBusy}
                  aria-label={text.remove(photo.position + 1)}
                >
                  {messages.common.delete}
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {photos.length > 0 && <p className="text-xs text-muted">{text.useAsIsHint}</p>}
      {photos.length > 0 && (
        <LikenessChoice
          value={
            update.isPending && update.variables?.changes.likeness
              ? update.variables.changes.likeness
              : (character.likeness ?? "realistic_3d")
          }
          isDisabled={isBusy || update.isPending}
          onChange={(likeness) =>
            update.mutate(
              { characterId: character.id, changes: { likeness } },
              { onSuccess: onChanged },
            )
          }
        />
      )}

      {isDescribing && !describe.isPending && (
        <p role="status" className="text-xs text-muted-strong">
          {text.describingNow}
        </p>
      )}
      {suggestion && (
        <Alert tone="info" title={text.suggestion}>
          <div className="flex flex-col gap-2">
            <p>{suggestion.visual_description}</p>
            {suggestion.personality && (
              <p className="text-muted-strong">{suggestion.personality}</p>
            )}
            <div>
              <Button size="sm" onClick={applySuggestion} isLoading={update.isPending}>
                {text.useSuggestion}
              </Button>
            </div>
          </div>
        </Alert>
      )}

      {isAdding && (
        <form onSubmit={handleUpload} noValidate className="flex flex-col gap-3">
          <PhotoFields
            choice={choice}
            onChange={setChoice}
            inputKey={inputKey}
            isDisabled={upload.isPending}
            error={error}
          />
          <div className="flex justify-end gap-2">
            <Button
              variant="ghost"
              onClick={() => {
                setIsAdding(false);
                setError(null);
              }}
              disabled={upload.isPending}
            >
              {messages.common.cancel}
            </Button>
            <Button type="submit" variant="primary" isLoading={upload.isPending}>
              {upload.isPending ? text.uploading : text.add}
            </Button>
          </div>
        </form>
      )}

      {[upload.error, remove.error, describe.error, asIs.error, update.error].map(
        (failure, index) => (failure ? <ErrorAlert key={index} error={failure} /> : null),
      )}
      <ConfirmDialog
        isOpen={isConfirmingLook}
        title={messages.studio.lookConfirmTitle}
        confirmLabel={messages.studio.lookConfirm}
        confirmVariant="primary"
        isConfirming={update.isPending}
        onConfirm={saveSuggestion}
        onCancel={() => setIsConfirmingLook(false)}
      >
        {messages.studio.lookConfirmBody}
      </ConfirmDialog>
    </section>
  );
}
