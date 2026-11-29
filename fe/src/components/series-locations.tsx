"use client";

import { useState, type FormEvent } from "react";

import { DeletionSize } from "@/components/deletion-dialogs";
import { StageLoadError } from "@/components/stage-layout";
import { uploadErrorMessage } from "@/components/style-image-uploader";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { EmptyState } from "@/components/ui/empty-state";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { FilePicker } from "@/components/ui/file-picker";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import {
  useDeleteLocation,
  useSeries,
  useUpdateLocation,
  useUploadLocation,
} from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { LocationRead } from "@/lib/api-client";

/** Mirrors `MAX_LOCATIONS_PER_SERIES` (backend). */
export const MAX_LOCATIONS = 20;

export const TEXTAREA_CLASSES =
  "block min-h-20 w-full rounded-control border border-border-strong/70 bg-surface-inset px-3 py-2 text-sm text-foreground placeholder:text-muted hover:border-border-strong focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed disabled:opacity-60";

const ACCEPTED_TYPES = "image/png,image/jpeg,image/webp";

/** The series Locations tab: the places its episodes keep coming back to. */
export function SeriesLocations({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const text = messages.locations;
  const { data: series, error, refetch } = useSeries(seriesId);

  if (error) {
    return <StageLoadError error={error} onRetry={() => void refetch()} />;
  }
  if (!series) {
    return <div className="h-40 animate-pulse rounded-card bg-surface-subtle" />;
  }
  const locations = series.locations;
  const isFull = locations.length >= MAX_LOCATIONS;
  const frameClass = series.aspect_ratio === "9:16" ? "aspect-[9/16]" : "aspect-video";

  return (
    <div className="flex flex-col gap-6">
      <p className="max-w-3xl text-sm text-muted-strong">{text.intro}</p>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
        <section aria-labelledby="locations-title" className="flex flex-col gap-3">
          <div className="flex items-baseline justify-between gap-3">
            <h2 id="locations-title" className="font-display text-lg font-semibold">
              {text.listTitle}
            </h2>
            <p className="timecode text-xs text-muted">
              {text.count(locations.length, MAX_LOCATIONS)}
            </p>
          </div>
          {locations.length === 0 ? (
            <EmptyState body={text.empty} />
          ) : (
            <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {locations.map((location) => (
                <li key={location.id} className="flex">
                  <LocationCard seriesId={seriesId} location={location} frameClass={frameClass} />
                </li>
              ))}
            </ul>
          )}
        </section>
        {isFull ? (
          <Alert tone="info">{text.full(MAX_LOCATIONS)}</Alert>
        ) : (
          <LocationUploadForm seriesId={seriesId} />
        )}
      </div>
    </div>
  );
}

function LocationCard({
  seriesId,
  location,
  frameClass,
}: {
  seriesId: string;
  location: LocationRead;
  frameClass: string;
}) {
  const messages = useMessages();
  const text = messages.locations;
  const update = useUpdateLocation(seriesId);
  const remove = useDeleteLocation(seriesId);
  const [isEditing, setIsEditing] = useState(false);
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);
  const [name, setName] = useState(location.name);
  const [description, setDescription] = useState(location.description);

  function startEditing() {
    setName(location.name);
    setDescription(location.description);
    update.reset();
    setIsEditing(true);
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (name.trim() === "") {
      return;
    }
    update.mutate(
      { locationId: location.id, body: { name: name.trim(), description: description.trim() } },
      { onSuccess: () => setIsEditing(false) },
    );
  }

  return (
    <Card className="flex w-full flex-col overflow-hidden">
      <div className={`relative ${frameClass} bg-media`}>
        <MediaImage
          fileUrl={location.file_url}
          alt={text.alt(location.name)}
          sizes="(min-width: 1280px) 300px, (min-width: 640px) 45vw, 100vw"
          className="absolute inset-0 size-full object-cover"
        />
      </div>
      {isEditing ? (
        <form onSubmit={save} className="flex flex-col gap-3 p-4">
          <Field label={text.name}>
            {(props) => (
              <input
                {...props}
                value={name}
                maxLength={80}
                required
                onChange={(event) => setName(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
          <Field label={text.description} hint={text.editHint}>
            {(props) => (
              <textarea
                {...props}
                value={description}
                maxLength={1000}
                onChange={(event) => setDescription(event.target.value)}
                className={TEXTAREA_CLASSES}
              />
            )}
          </Field>
          {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
          <div className="flex flex-wrap gap-2">
            <Button
              type="submit"
              size="sm"
              variant="primary"
              isLoading={update.isPending}
              disabled={name.trim() === ""}
            >
              {update.isPending ? text.saving : text.save}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={update.isPending}
              onClick={() => setIsEditing(false)}
            >
              {text.cancel}
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-1 flex-col gap-3 p-4">
          <div className="flex min-w-0 flex-col gap-1">
            <h3 className="font-medium break-words">{location.name}</h3>
            <p className="line-clamp-3 text-sm text-muted-strong">
              {location.description || <span className="text-muted">{text.noDescription}</span>}
            </p>
          </div>
          {remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />}
          <div className="mt-auto flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="secondary"
              aria-label={text.editLabel(location.name)}
              onClick={startEditing}
            >
              {text.edit}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              aria-label={text.removeLabel(location.name)}
              disabled={remove.isPending}
              onClick={() => {
                remove.reset();
                setIsConfirmingDelete(true);
              }}
            >
              {text.remove}
            </Button>
          </div>
        </div>
      )}
      <ConfirmDialog
        isOpen={isConfirmingDelete}
        title={text.removeTitle(location.name)}
        confirmLabel={text.removeConfirm}
        confirmVariant="danger"
        isConfirming={remove.isPending}
        onCancel={() => setIsConfirmingDelete(false)}
        onConfirm={() =>
          remove.mutate(location.id, { onSettled: () => setIsConfirmingDelete(false) })
        }
      >
        {text.removeBody}
        <DeletionSize item={{ type: "location", id: location.id }} isOpen={isConfirmingDelete} />
      </ConfirmDialog>
    </Card>
  );
}

function LocationUploadForm({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const text = messages.locations;
  const upload = useUploadLocation(seriesId);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [inputKey, setInputKey] = useState(0);
  const canAdd = file !== null && name.trim() !== "" && !upload.isPending;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canAdd || file === null) {
      return;
    }
    upload.mutate(
      { file, name: name.trim(), description: description.trim() },
      {
        onSuccess: () => {
          setFile(null);
          setName("");
          setDescription("");
          setInputKey((key) => key + 1);
        },
      },
    );
  }

  return (
    <Card className="flex flex-col gap-4 p-5">
      <h2 className="flex items-center gap-2 font-display text-lg font-semibold">
        <Icon name="pin" className="size-4 text-muted" />
        {text.addTitle}
      </h2>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label={text.file} hint={text.fileHint}>
          {(props) => (
            <FilePicker
              key={inputKey}
              control={props}
              files={file ? [file] : []}
              accept={ACCEPTED_TYPES}
              onChange={(files) => setFile(files[0] ?? null)}
            />
          )}
        </Field>
        <Field label={text.name}>
          {(props) => (
            <input
              {...props}
              value={name}
              maxLength={80}
              onChange={(event) => setName(event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field label={text.description} hint={text.descriptionHint}>
          {(props) => (
            <textarea
              {...props}
              value={description}
              maxLength={1000}
              onChange={(event) => setDescription(event.target.value)}
              className={TEXTAREA_CLASSES}
            />
          )}
        </Field>
        {upload.error && (
          <Alert tone="error" onDismiss={() => upload.reset()}>
            {uploadErrorMessage(upload.error, messages)}
          </Alert>
        )}
        <Button
          type="submit"
          variant="primary"
          isLoading={upload.isPending}
          disabled={!canAdd}
          className="self-start"
        >
          <Icon name="upload" />
          {upload.isPending ? text.adding : text.add}
        </Button>
      </form>
    </Card>
  );
}
