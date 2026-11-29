"use client";

import { useState } from "react";

import { DeletionSize } from "@/components/deletion-dialogs";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useToast } from "@/components/ui/toast";
import { useDeletePublishKit, useDeleteThumbnails } from "@/hooks/use-deletion";
import { useJobPolling } from "@/hooks/use-job-polling";
import {
  useGeneratePublishKit,
  useGenerateThumbnail,
  usePublishKit,
  useUpdatePublishKit,
} from "@/hooks/use-publish";
import { useMessages } from "@/i18n/locale-provider";
import { downloadUrl, mediaUrl, type PublishKitRead } from "@/lib/api-client";
import { chapterLines, descriptionWithChapters, parseTags } from "@/lib/publish";

/** What the video needs to be posted: title, description, tags, chapters, thumbnail. */
export function PublishKitPanel({ projectId }: { projectId: string }) {
  const messages = useMessages();
  const text = messages.publish;
  const kit = usePublishKit(projectId);
  const { activeJobs } = useJobPolling(projectId);
  const generate = useGeneratePublishKit(projectId);
  const thumbnail = useGenerateThumbnail(projectId);
  const isWriting =
    generate.isPending || activeJobs.some((job) => job.job_type === "write_publish_kit");
  const isDrawing =
    thumbnail.isPending || activeJobs.some((job) => job.job_type === "generate_thumbnail");
  const data = kit.data;
  const hasText = data !== undefined && data.title !== "";
  const hasThumbnail = Boolean(data?.thumbnail_url);
  const removeKit = useDeletePublishKit(projectId);
  const removeThumbnails = useDeleteThumbnails(projectId);
  const [confirming, setConfirming] = useState<"kit" | "thumbnails" | null>(null);
  const { showToast } = useToast();
  const isRemoving = removeKit.isPending || removeThumbnails.isPending;

  function handleDelete() {
    const mutation = confirming === "kit" ? removeKit : removeThumbnails;
    mutation.mutate(undefined, {
      onSuccess: () => showToast({ tone: "success", message: text.deleted }),
      onSettled: () => setConfirming(null),
    });
  }

  return (
    <Card className="flex flex-col gap-5 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="flex items-center gap-2 text-base font-semibold">
            <Icon name="share" className="size-4 text-muted" />
            {text.title}
          </h3>
          <p className="text-sm text-muted-strong">{text.intro}</p>
        </div>
        <Button
          variant={hasText ? "secondary" : "primary"}
          onClick={() => generate.mutate()}
          isLoading={isWriting}
          disabled={isWriting}
        >
          <Icon name="sparkle" />
          {isWriting ? text.writing : hasText ? text.rewrite : text.write}
        </Button>
      </div>
      {generate.error && <ErrorAlert error={generate.error} onDismiss={() => generate.reset()} />}
      {data && hasText && <KitEditor key={kitKey(data)} projectId={projectId} kit={data} />}
      {(hasText || hasThumbnail) && (
        <div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setConfirming("kit")}
            disabled={isWriting || isDrawing}
          >
            <Icon name="close" className="size-3.5" />
            {text.deleteKit}
          </Button>
        </div>
      )}
      {removeKit.error && (
        <ErrorAlert error={removeKit.error} onDismiss={() => removeKit.reset()} />
      )}

      <div className="flex flex-col gap-3 border-t border-border pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-semibold">{text.thumbnail}</h4>
          <div className="flex flex-wrap gap-2">
            {hasThumbnail && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setConfirming("thumbnails")}
                disabled={isDrawing}
              >
                {text.deleteThumbnails}
              </Button>
            )}
            {data?.thumbnail_url && (
              <a
                href={downloadUrl(data.thumbnail_url)}
                download
                className={buttonClasses("secondary", "sm")}
              >
                {text.download}
              </a>
            )}
            <Button
              size="sm"
              onClick={() => thumbnail.mutate()}
              isLoading={isDrawing}
              disabled={isDrawing}
            >
              {isDrawing ? text.drawing : data?.thumbnail_url ? text.drawAgain : text.draw}
            </Button>
          </div>
        </div>
        <p className="text-xs text-muted">{text.thumbnailHint}</p>
        {removeThumbnails.error && (
          <ErrorAlert error={removeThumbnails.error} onDismiss={() => removeThumbnails.reset()} />
        )}
        {thumbnail.error && (
          <ErrorAlert error={thumbnail.error} onDismiss={() => thumbnail.reset()} />
        )}
        {data?.thumbnail_url && (
          // eslint-disable-next-line @next/next/no-img-element -- API media, served as is.
          <img
            src={mediaUrl(data.thumbnail_url)}
            alt={text.thumbnailAlt}
            className="w-full max-w-md rounded-control ring-1 ring-border"
          />
        )}
      </div>
      <ConfirmDialog
        isOpen={confirming !== null}
        title={confirming === "kit" ? text.deleteKitTitle : text.deleteThumbnailsTitle}
        confirmLabel={messages.common.delete}
        isConfirming={isRemoving}
        onConfirm={handleDelete}
        onCancel={() => setConfirming(null)}
      >
        {confirming === "kit" ? text.deleteKitBody : text.deleteThumbnailsBody}
        {confirming && (
          <DeletionSize
            item={{ type: confirming === "kit" ? "publish_kit" : "thumbnails", id: projectId }}
            isOpen
          />
        )}
      </ConfirmDialog>
    </Card>
  );
}

function kitKey(kit: PublishKitRead): string {
  return JSON.stringify([kit.title, kit.description, kit.tags, kit.chapters]);
}

function KitEditor({ projectId, kit }: { projectId: string; kit: PublishKitRead }) {
  const messages = useMessages();
  const text = messages.publish;
  const update = useUpdatePublishKit(projectId);
  const { showToast } = useToast();
  const [title, setTitle] = useState(kit.title);
  const [description, setDescription] = useState(kit.description);
  const [tags, setTags] = useState(kit.tags.join(", "));
  const isChanged =
    title !== kit.title || description !== kit.description || tags !== kit.tags.join(", ");
  const chapters = chapterLines(kit);

  function copy(value: string) {
    navigator.clipboard
      .writeText(value)
      .then(() => showToast({ tone: "success", message: text.copied }))
      .catch(() => showToast({ tone: "error", message: text.copyFailed }));
  }

  return (
    <div className="flex flex-col gap-4">
      <Field label={text.videoTitle}>
        {(props) => (
          <input
            {...props}
            value={title}
            maxLength={100}
            onChange={(event) => setTitle(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <Field label={text.description}>
        {(props) => (
          <textarea
            {...props}
            value={description}
            rows={5}
            maxLength={5000}
            onChange={(event) => setDescription(event.target.value)}
            className={`${TEXTAREA_CLASSES} min-h-28`}
          />
        )}
      </Field>
      <Field label={text.tags} hint={text.tagsHint}>
        {(props) => (
          <input
            {...props}
            value={tags}
            onChange={(event) => setTags(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <div className="flex flex-col gap-2">
        <p className="text-sm font-medium">{text.chapters}</p>
        {chapters ? (
          <pre className="timecode rounded-control bg-surface-subtle p-3 text-xs whitespace-pre-wrap">
            {chapters}
          </pre>
        ) : (
          <p className="text-xs text-muted">{text.noChapters}</p>
        )}
      </div>
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="primary"
          size="sm"
          isLoading={update.isPending}
          disabled={!isChanged}
          onClick={() =>
            update.mutate(
              { title, description, tags: parseTags(tags) },
              { onSuccess: () => showToast({ tone: "success", message: text.saved }) },
            )
          }
        >
          {update.isPending ? messages.common.saving : messages.common.save}
        </Button>
        <Button size="sm" variant="secondary" onClick={() => copy(title)}>
          {text.copyTitle}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => copy(descriptionWithChapters({ description, chapters: kit.chapters }))}
        >
          {text.copyDescription}
        </Button>
        <Button size="sm" variant="secondary" onClick={() => copy(parseTags(tags).join(", "))}>
          {text.copyTags}
        </Button>
      </div>
    </div>
  );
}
