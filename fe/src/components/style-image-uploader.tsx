"use client";

import { useId, useState, type ChangeEvent } from "react";

import { Alert } from "@/components/ui/alert";
import { FOCUS_RING } from "@/components/ui/button";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useDeleteStyleImage, useUploadStyleImage } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import { ApiError, type StyleImageRead } from "@/lib/api-client";
import { toReadableError } from "@/lib/error-message";

/** Mirrors `SERIES_MAX_STYLE_IMAGES` (backend default). */
export const MAX_STYLE_IMAGES = 3;

const ACCEPTED_TYPES = "image/png,image/jpeg,image/webp";

/** The message for a failed upload: the server's reason, said plainly. */
export function uploadErrorMessage(error: unknown, messages: Messages): string {
  if (error instanceof ApiError) {
    if (error.status === 413) {
      return messages.styleImages.tooLarge;
    }
    if (error.status === 422 && error.code === "validation_error") {
      return messages.styleImages.wrongType;
    }
  }
  return toReadableError(error, messages).message;
}

interface StyleImageUploaderProps {
  seriesId: string;
  images: StyleImageRead[];
}

export function StyleImageUploader({ seriesId, images }: StyleImageUploaderProps) {
  const messages = useMessages();
  const inputId = useId();
  const hintId = useId();
  const upload = useUploadStyleImage(seriesId);
  const remove = useDeleteStyleImage(seriesId);
  const [failedFileName, setFailedFileName] = useState<string | null>(null);
  const isFull = images.length >= MAX_STYLE_IMAGES;

  function handleFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Reset so choosing the same file again fires `change` again.
    event.target.value = "";
    if (!file) {
      return;
    }
    setFailedFileName(null);
    upload.mutate(file, { onError: () => setFailedFileName(file.name) });
  }

  return (
    <div className="flex flex-col gap-3">
      <p id={hintId} className="text-sm text-muted-strong">
        {messages.styleImages.intro(MAX_STYLE_IMAGES)}
      </p>

      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {images.map((image) => {
          const isRemoving = remove.isPending && remove.variables === image.id;
          return (
            <li
              key={image.id}
              className="group relative aspect-square overflow-hidden rounded-control bg-surface-subtle ring-1 ring-border"
            >
              <MediaImage
                fileUrl={image.file_url}
                alt={messages.styleImages.alt(image.position + 1)}
                sizes="(min-width: 640px) 200px, 50vw"
                className={`size-full object-cover ${isRemoving ? "opacity-40" : ""}`}
              />
              <button
                type="button"
                onClick={() => remove.mutate(image.id)}
                disabled={remove.isPending}
                aria-label={messages.styleImages.remove(image.position + 1)}
                title={messages.styleImages.remove(image.position + 1)}
                className={`absolute top-1.5 right-1.5 flex size-8 items-center justify-center rounded-pill bg-media/70 text-media-foreground hover:bg-surface disabled:opacity-50 ${FOCUS_RING}`}
              >
                {isRemoving ? (
                  <Spinner />
                ) : (
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 20 20"
                    className="size-4"
                    fill="currentColor"
                  >
                    <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
                  </svg>
                )}
              </button>
            </li>
          );
        })}
        {!isFull && (
          <li className="aspect-square">
            <label
              htmlFor={inputId}
              className="flex size-full cursor-pointer flex-col items-center justify-center gap-2 rounded-control border-2 border-dashed p-3 text-center text-sm font-medium text-muted-strong hover:border-focus has-disabled:cursor-not-allowed has-disabled:opacity-60 has-focus-visible:outline-2 has-focus-visible:outline-focus hover:text-foreground"
            >
              {upload.isPending ? (
                <Spinner className="size-5" />
              ) : (
                <svg aria-hidden="true" viewBox="0 0 20 20" className="size-6" fill="currentColor">
                  <path d="M10 3a.75.75 0 0 1 .75.75v5.5h5.5a.75.75 0 0 1 0 1.5h-5.5v5.5a.75.75 0 0 1-1.5 0v-5.5h-5.5a.75.75 0 0 1 0-1.5h5.5v-5.5A.75.75 0 0 1 10 3Z" />
                </svg>
              )}
              {upload.isPending ? messages.styleImages.uploading : messages.styleImages.add}
              <input
                id={inputId}
                type="file"
                accept={ACCEPTED_TYPES}
                onChange={handleFile}
                disabled={upload.isPending}
                aria-describedby={hintId}
                className="sr-only"
              />
            </label>
          </li>
        )}
      </ul>

      {isFull && (
        <p className="text-xs text-muted">{messages.styleImages.full(MAX_STYLE_IMAGES)}</p>
      )}
      {upload.error && (
        <Alert
          tone="error"
          title={messages.styleImages.uploadFailedTitle(failedFileName ?? "")}
          onDismiss={() => {
            upload.reset();
            setFailedFileName(null);
          }}
        >
          {uploadErrorMessage(upload.error, messages)}
        </Alert>
      )}
      {remove.error && (
        <Alert tone="error" onDismiss={() => remove.reset()}>
          {toReadableError(remove.error, messages).message}
        </Alert>
      )}
    </div>
  );
}
