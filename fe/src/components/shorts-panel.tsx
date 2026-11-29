"use client";

import { useState, type FormEvent } from "react";

import { DeletionSize } from "@/components/deletion-dialogs";
import { EndCardNote } from "@/components/end-card-note";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon } from "@/components/ui/icon";
import { useCreateShort, useDeleteShort, useShorts } from "@/hooks/use-shorts";
import { useMessages } from "@/i18n/locale-provider";
import { downloadUrl, mediaUrl, type ProjectRead, type ShortRead } from "@/lib/api-client";
import { formatDuration } from "@/lib/voiceover";

type Framing = "blur" | "crop";

/** Vertical shorts cut from the finished video: choose scenes, framing, and captions. */
export function ShortsPanel({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const text = messages.shorts;
  const shorts = useShorts(project.id);
  const create = useCreateShort(project.id);
  const remove = useDeleteShort(project.id);
  const [selected, setSelected] = useState<string[]>([]);
  const [framing, setFraming] = useState<Framing>("blur");
  const [hasCaptions, setHasCaptions] = useState(true);
  const [shortToDelete, setShortToDelete] = useState<string | null>(null);
  const isVertical = project.aspect_ratio === "9:16";

  function toggle(sceneId: string) {
    setSelected((current) =>
      current.includes(sceneId) ? current.filter((id) => id !== sceneId) : [...current, sceneId],
    );
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (selected.length === 0) {
      return;
    }
    create.mutate(
      { scene_ids: selected, framing, has_captions: hasCaptions },
      { onSuccess: () => setSelected([]) },
    );
  }

  return (
    <Card className="flex flex-col gap-5 p-5">
      <div className="flex flex-col gap-1">
        <h3 className="flex items-center gap-2 text-base font-semibold">
          <Icon name="scissors" className="size-4 text-muted" />
          {text.title}
        </h3>
        <p className="text-sm text-muted-strong">{text.intro}</p>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <fieldset className="flex flex-col gap-2" disabled={create.isPending}>
          <legend className="mb-2 text-sm font-medium">{text.scenes}</legend>
          <ul className="grid gap-2 sm:grid-cols-2">
            {project.scenes.map((scene, index) => (
              <li key={scene.id}>
                <label className="flex min-h-10 cursor-pointer items-start gap-2 rounded-control border border-border px-3 py-2 text-sm has-checked:border-foreground/60 has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus">
                  <input
                    type="checkbox"
                    checked={selected.includes(scene.id)}
                    onChange={() => toggle(scene.id)}
                    className="mt-0.5 size-4 shrink-0 accent-foreground"
                  />
                  <span className="min-w-0">
                    <span className="font-medium">{text.scene(index + 1)}</span>
                    <span className="line-clamp-1 text-xs text-muted">
                      {scene.narration || scene.lines[0]?.text || scene.image_prompt}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
        {!isVertical && (
          <fieldset className="flex flex-col gap-2" disabled={create.isPending}>
            <legend className="mb-2 text-sm font-medium">{text.framing}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {(["blur", "crop"] as const).map((item) => (
                <label
                  key={item}
                  className="flex min-h-10 cursor-pointer items-center gap-2 rounded-control border border-border px-3 text-sm has-checked:border-foreground/60 has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus"
                >
                  <input
                    type="radio"
                    name={`short-framing-${project.id}`}
                    checked={framing === item}
                    onChange={() => setFraming(item)}
                    className="size-4 accent-foreground"
                  />
                  {text.framings[item]}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={hasCaptions}
            onChange={(event) => setHasCaptions(event.target.checked)}
            className="size-4 accent-foreground"
          />
          {text.captions}
        </label>
        {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
        <div>
          <Button
            type="submit"
            variant="primary"
            isLoading={create.isPending}
            disabled={selected.length === 0}
          >
            {create.isPending ? messages.common.starting : text.make(selected.length)}
          </Button>
        </div>
      </form>

      {remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />}
      {(shorts.data ?? []).length > 0 && (
        <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
          {(shorts.data ?? []).map((short) => (
            <ShortItem
              key={short.id}
              short={short}
              isDeleting={remove.isPending && remove.variables === short.id}
              onDelete={() => setShortToDelete(short.id)}
            />
          ))}
        </ul>
      )}
      <ConfirmDialog
        isOpen={shortToDelete !== null}
        title={text.deleteTitle}
        confirmLabel={text.delete}
        isConfirming={remove.isPending}
        onConfirm={() => {
          if (shortToDelete) {
            remove.mutate(shortToDelete, { onSettled: () => setShortToDelete(null) });
          }
        }}
        onCancel={() => setShortToDelete(null)}
      >
        {text.deleteBody}
        {shortToDelete && <DeletionSize item={{ type: "short", id: shortToDelete }} isOpen />}
      </ConfirmDialog>
    </Card>
  );
}

function ShortItem({
  short,
  isDeleting,
  onDelete,
}: {
  short: ShortRead;
  isDeleting: boolean;
  onDelete: () => void;
}) {
  const messages = useMessages();
  const text = messages.shorts;
  return (
    <li className="flex flex-col gap-2">
      <div className="relative aspect-[9/16] max-w-full overflow-hidden rounded-control bg-media">
        {short.file_url ? (
          <video
            src={mediaUrl(short.file_url)}
            controls
            preload="metadata"
            aria-label={text.playerLabel}
            className="absolute inset-0 size-full object-contain"
          />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center p-3 text-center text-xs text-media-foreground">
            {short.status === "failed" ? short.error_message : text.making}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-1">
        <StatusBadge status={short.status} />
        {short.duration_ms !== null && (
          <span className="timecode text-xs text-muted">{formatDuration(short.duration_ms)}</span>
        )}
      </div>
      {short.has_end_card && short.file_url && <EndCardNote />}
      <div className="flex flex-wrap gap-2">
        {short.file_url && (
          <a
            href={downloadUrl(short.file_url)}
            download
            className={buttonClasses("secondary", "sm")}
          >
            {text.download}
          </a>
        )}
        {short.status !== "generating" && (
          <Button size="sm" variant="ghost" onClick={onDelete} isLoading={isDeleting}>
            {text.delete}
          </Button>
        )}
      </div>
    </li>
  );
}
