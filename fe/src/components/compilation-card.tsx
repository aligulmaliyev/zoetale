"use client";

import { useState } from "react";

import { CompilationEditor, type CompilationValues } from "@/components/compilation-editor";
import { DeletionSize } from "@/components/deletion-dialogs";
import { InvalidationNotice } from "@/components/invalidation-notice";
import { JobProgressBar } from "@/components/job-progress-bar";
import type { AspectRatio } from "@/components/scene-image-card";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EndCardNote } from "@/components/end-card-note";
import { VideoPlayer } from "@/components/video-player";
import { workPose, Zoe } from "@/components/zoe";
import {
  useApproveCompilationRender,
  useDeleteCompilation,
  useRenderCompilation,
  useUpdateCompilation,
} from "@/hooks/use-export";
import { useMessages } from "@/i18n/locale-provider";
import {
  mediaUrl,
  type CompilationRead,
  type CompilationUpdate,
  type InvalidationRead,
  type JobRead,
} from "@/lib/api-client";
import { isSameOrder, type NumberedEpisode } from "@/lib/export";

interface CompilationCardProps {
  compilation: CompilationRead;
  episodes: NumberedEpisode[];
  aspectRatio: AspectRatio;
  /** The active job rendering its current version, or null. */
  renderJob: JobRead | null;
}

/** Only what changed is sent: a title-only change keeps the rendered video. */
function changesOf(compilation: CompilationRead, values: CompilationValues): CompilationUpdate {
  const changes: CompilationUpdate = {};
  if (values.title !== compilation.title) {
    changes.title = values.title;
  }
  const currentIds = compilation.episodes.map((item) => item.project_id);
  if (!isSameOrder(values.project_ids, currentIds)) {
    changes.project_ids = values.project_ids;
  }
  if (values.has_title_cards !== compilation.has_title_cards) {
    changes.has_title_cards = values.has_title_cards;
  }
  if (values.title_card_seconds !== compilation.title_card_seconds) {
    changes.title_card_seconds = values.title_card_seconds;
  }
  return changes;
}

export function CompilationCard({
  compilation,
  episodes,
  aspectRatio,
  renderJob,
}: CompilationCardProps) {
  const messages = useMessages();
  const [isEditing, setIsEditing] = useState(false);
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const update = useUpdateCompilation(compilation.id);
  const render = useRenderCompilation(compilation.series_id, compilation.id);
  const approve = useApproveCompilationRender(compilation.series_id, compilation.id);
  const remove = useDeleteCompilation(compilation.series_id);

  const current = compilation.current_render;
  const isRendering = current?.status === "generating";
  const error = update.error ?? render.error ?? approve.error ?? remove.error;

  function save(values: CompilationValues) {
    const changes = changesOf(compilation, values);
    if (Object.keys(changes).length === 0) {
      setIsEditing(false);
      return;
    }
    update.mutate(changes, {
      onSuccess: (result) => {
        setInvalidations(result.invalidations);
        setIsEditing(false);
      },
    });
  }

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="text-base font-semibold break-words">{compilation.title}</h3>
          <p className="text-sm text-muted-strong">
            {messages.export.episodeCount(compilation.episodes.length)}
            {compilation.has_title_cards && ` · ${messages.export.titleCards}`}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {current && <StatusBadge status={current.status} />}
          {!isEditing && (
            <Button size="sm" onClick={() => setIsEditing(true)} disabled={isRendering}>
              {messages.export.edit}
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            aria-label={messages.export.deleteLabel(compilation.title)}
            onClick={() => setIsConfirmingDelete(true)}
            disabled={isRendering}
          >
            {messages.common.delete}
          </Button>
        </div>
      </div>

      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />

      {isEditing ? (
        <>
          {current && <Alert tone="info">{messages.export.changesMakeDraft}</Alert>}
          <CompilationEditor
            episodes={episodes}
            initial={{
              title: compilation.title,
              project_ids: compilation.episodes.map((item) => item.project_id),
              has_title_cards: compilation.has_title_cards,
              title_card_seconds: compilation.title_card_seconds,
            }}
            submitLabel={messages.export.saveChanges}
            isSubmitting={update.isPending}
            onSubmit={save}
            onCancel={() => setIsEditing(false)}
          />
        </>
      ) : (
        <ol className="flex list-decimal flex-col gap-0.5 pl-6 text-sm">
          {compilation.episodes.map((item) => (
            <li key={item.project_id}>
              <span className="break-words">{item.title}</span>
              {!item.is_completed && (
                <span className="ml-2 text-xs font-medium text-accent-strong">
                  {messages.export.notCompleted}
                </span>
              )}
            </li>
          ))}
        </ol>
      )}

      {!isEditing && (
        <>
          {isRendering ? (
            <div className="flex items-center gap-4">
              <Zoe pose={workPose(renderJob?.status)} size={64} />
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <p className="text-sm font-medium">{messages.export.rendering}</p>
                <p className="text-xs text-muted">{messages.export.renderingBody}</p>
                <JobProgressBar
                  job={renderJob}
                  label={messages.export.progressLabel}
                  queuedText={messages.export.queued}
                />
              </div>
            </div>
          ) : (
            current?.file_url &&
            current.status !== "failed" && (
              <div className="flex flex-col gap-2">
                <VideoPlayer
                  fileUrl={current.file_url}
                  aspectRatio={aspectRatio}
                  label={messages.export.playerLabel(compilation.title)}
                />
                {current.status === "pending_approval" ? (
                  <div className="flex items-center gap-3">
                    <Zoe pose="happy" size={64} />
                    <p className="text-xs text-muted">{messages.export.version(current.version)}</p>
                  </div>
                ) : (
                  <p className="text-xs text-muted">{messages.export.version(current.version)}</p>
                )}
                {current.has_end_card && <EndCardNote />}
              </div>
            )
          )}
          {current?.status === "failed" && (
            <Alert tone="error" title={messages.export.failed}>
              {current.error_message}
            </Alert>
          )}
          {!compilation.is_ready_to_render && (
            <Alert tone="warning">{messages.export.notReadyToRender}</Alert>
          )}
          {!isRendering && (
            <div className="flex flex-wrap gap-2">
              {current?.status === "pending_approval" && (
                <Button
                  variant="accent"
                  onClick={() => approve.mutate()}
                  isLoading={approve.isPending}
                >
                  {messages.export.approve}
                </Button>
              )}
              <Button
                variant={current?.status === "pending_approval" ? "secondary" : "primary"}
                onClick={() => render.mutate()}
                isLoading={render.isPending}
                disabled={!compilation.is_ready_to_render || current?.status === "approved"}
              >
                {current ? messages.export.renderAgain : messages.export.render}
              </Button>
              {current?.file_url && current.status !== "draft" && (
                <a
                  href={`${mediaUrl(current.file_url)}&download=true`}
                  className={buttonClasses("secondary")}
                >
                  {messages.export.download}
                </a>
              )}
            </div>
          )}
        </>
      )}

      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            update.reset();
            render.reset();
            approve.reset();
            remove.reset();
          }}
        />
      )}

      <ConfirmDialog
        isOpen={isConfirmingDelete}
        title={messages.export.deleteTitle}
        confirmLabel={messages.common.delete}
        isConfirming={remove.isPending}
        onConfirm={() =>
          remove.mutate(compilation.id, { onSettled: () => setIsConfirmingDelete(false) })
        }
        onCancel={() => setIsConfirmingDelete(false)}
      >
        {messages.export.deleteBody}
        <DeletionSize
          item={{ type: "compilation", id: compilation.id }}
          isOpen={isConfirmingDelete}
        />
      </ConfirmDialog>
    </Card>
  );
}
