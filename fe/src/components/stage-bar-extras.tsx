"use client";

import { useMemo, useState } from "react";

import { AmountText } from "@/components/credits";
import { FullPreviewPlayer } from "@/components/full-preview-player";
import { MediaDialog } from "@/components/media-dialog";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useClipEstimate } from "@/hooks/use-animation";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectRead } from "@/lib/api-client";
import { previewSequence } from "@/lib/full-preview";
import { isStageBefore } from "@/lib/stage-gates";

/** "▶ Episode": the whole cut so far (every scene with a finished clip and approved voiceover)
 * in the full preview player, from any stage. */
export function PlayAllButton({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const text = messages.stageBar;
  const [isOpen, setIsOpen] = useState(false);
  const shotCount = useMemo(() => previewSequence(project, null).shots.length, [project]);
  const isEpisode = project.format === "cartoon";
  const label = isEpisode ? text.playEpisodeLabel : text.playVideoLabel;
  return (
    <>
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        disabled={shotCount === 0}
        aria-label={label}
        title={shotCount === 0 ? text.nothingToPlay : label}
        className={`inline-flex h-control-sm items-center gap-1 rounded-control px-2 text-xs text-muted-strong hover:bg-surface-subtle hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent ${FOCUS_RING}`}
      >
        <Icon name="play" className="size-3.5" />
        {isEpisode ? text.playEpisode : text.playVideo}
      </button>
      {isOpen && (
        <MediaDialog
          title={messages.fullPreview.title}
          onClose={() => setIsOpen(false)}
          widthClassName={project.aspect_ratio === "9:16" ? "max-w-sm" : "max-w-4xl"}
        >
          <div className="rounded-card bg-surface p-3">
            <FullPreviewPlayer project={project} isBare />
          </div>
        </MediaDialog>
      )}
    </>
  );
}

/** "To finish ≈ $x" on the Animation stage: the missing clips and the sounds that would
 * follow them, from the clip estimate; nothing when there is nothing left to pay for. */
export function FinishEstimate({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const isOpen = !isStageBefore(project.stage, "animation") && project.stage !== "completed";
  const estimate = useClipEstimate(project.id, "missing", isOpen);
  const data = isOpen ? estimate.data : undefined;
  if (!data || data.scenes.length === 0) {
    return null;
  }
  const totalUsd = data.total_usd + data.ambience_total_usd;
  if (totalUsd <= 0) {
    return null;
  }
  return (
    <span className="timecode shrink-0 text-muted-strong" title={messages.stageBar.toFinishHint}>
      <AmountText usd={totalUsd}>{(amount) => messages.stageBar.toFinish(amount)}</AmountText>
    </span>
  );
}
