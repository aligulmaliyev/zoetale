"use client";

import { useEffect, useId, useRef, useState, type FocusEvent, type ReactNode } from "react";

import { PricedLabel } from "@/components/credits";
import { LimitHint } from "@/components/limit-hint";
import { ReuseVersionButton } from "@/components/reuse-version-button";
import { MediaVersionList } from "@/components/media-version-list";
import { SpeechReviewNotes } from "@/components/speech-review-notes";
import type { AspectRatio } from "@/components/scene-image-card";
import { KEEP_DRAFT_ATTRIBUTE, TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import {
  VersionBadge,
  WarningBadge,
  WorkspaceCentre,
  WorkspaceInspector,
  WorkspaceNotes,
  useWorkspaceKeys,
  type WorkspaceNote,
  type WorkspaceSceneArgs,
} from "@/components/stage-workspace";
import { RegenerateReasonField } from "@/components/regenerate-reason-field";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useScenePrices } from "@/hooks/use-project";
import { useRestoreSceneAudio, useSceneAudioVersions, useWaveform } from "@/hooks/use-voiceover";
import { useMessages } from "@/i18n/locale-provider";
import {
  mediaUrl,
  type InvalidationRead,
  type RegenerateReasonBody,
  type SceneRead,
} from "@/lib/api-client";
import { playedFraction } from "@/lib/waveform";
import { formatDuration } from "@/lib/voiceover";

const THUMBNAIL_CLASSES: Record<AspectRatio, string> = {
  "16:9": "aspect-video w-32",
  "9:16": "aspect-[9/16] w-20",
};

export interface SceneAudioRowProps {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
  narration: string;
  isDirty: boolean;
  isSaving: boolean;
  isApproving: boolean;
  isRegenerating: boolean;
  isConfirmingText: boolean;
  /** Audio actions are blocked, e.g. the project is back at an earlier stage. */
  isLocked: boolean;
  /** "Play all" is playing this scene. */
  isPlaying: boolean;
  error: unknown;
  onNarrationChange: (value: string) => void;
  onSaveNarration: () => void;
  onDiscardNarration: () => void;
  onConfirmText: () => void;
  onApprove: () => void;
  /** M33: with the reason the user picked (optional; kept on the job only). */
  onRegenerate: (reason?: RegenerateReasonBody) => void;
}

/** What the Voiceover workspace shares with every scene. */
export interface SceneAudioWorkspace {
  args: WorkspaceSceneArgs;
  toolbar: ReactNode;
  notices: ReactNode;
  /** In the footer next to the scene's own actions (approve every waiting audio). */
  footerExtra?: ReactNode;
  /** M36: what a restored version made stale (the page lists it). */
  onInvalidations?: (items: InvalidationRead[]) => void;
}

export function SceneAudioRow(props: SceneAudioRowProps & { workspace?: SceneAudioWorkspace }) {
  const {
    scene,
    sceneNumber,
    aspectRatio,
    narration,
    isDirty,
    isSaving,
    isApproving,
    isRegenerating,
    isConfirmingText,
    isLocked,
    isPlaying,
    error,
    onNarrationChange,
    onSaveNarration,
    onDiscardNarration,
    onConfirmText,
    onApprove,
    onRegenerate,
    workspace,
  } = props;
  const messages = useMessages();
  const prices = useScenePrices(scene.project_id, scene.id);
  const headingId = useId();
  const narrationId = useId();
  const narrationPanelId = useId();
  const rowRef = useRef<HTMLElement>(null);
  const viewerRef = useRef<HTMLDivElement>(null);
  const [isEditingNarration, setIsEditingNarration] = useState(false);
  const [isConfirmingRegenerate, setIsConfirmingRegenerate] = useState(false);
  const [reason, setReason] = useState<RegenerateReasonBody | null>(null);

  function regenerate() {
    onRegenerate(reason ?? undefined);
    setReason(null);
  }

  const audio = scene.current_audio;
  const status = audio?.status ?? null;
  const isScriptApproved = scene.script_status === "approved";
  const canGenerate = !isLocked && !isDirty && !isSaving && isScriptApproved;
  const isNarrationOpen = workspace !== undefined || isEditingNarration || isDirty;
  const needsTextConfirm = isDirty || scene.script_status === "pending_approval";
  const needsAttention = isDirty || status === "pending_approval" || needsTextConfirm;
  const canRegenerate = audio !== null && status !== "generating" && status !== "failed";

  useEffect(() => {
    if (isPlaying) {
      rowRef.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    }
  }, [isPlaying]);

  useWorkspaceKeys({
    isActive: workspace?.args.isSelected ?? false,
    onMove: (offset) => workspace?.args.selectOffset(offset),
    onApprove: () => {
      if (status === "pending_approval" && !isLocked && !isApproving) {
        onApprove();
      }
    },
    onRegenerate: () => {
      if (canRegenerate && canGenerate && !isRegenerating) {
        setIsConfirmingRegenerate(true);
      }
    },
    viewerRef,
  });

  function handleBlur(event: FocusEvent<HTMLTextAreaElement>) {
    const next = event.relatedTarget;
    if (next instanceof HTMLElement && next.closest(`[${KEEP_DRAFT_ATTRIBUTE}]`)) {
      return;
    }
    if (isDirty) {
      onSaveNarration();
    }
  }

  const narrationBlock = (
    <div className="flex flex-col gap-2">
      {!isNarrationOpen && (
        <p className="text-sm text-muted-strong">
          <span className="sr-only">{messages.audio.narration}: </span>
          {scene.narration}
        </p>
      )}
      {workspace ? (
        <label htmlFor={narrationId} className="text-sm font-medium">
          {messages.audio.narration}
        </label>
      ) : (
        <button
          type="button"
          aria-expanded={isNarrationOpen}
          aria-controls={narrationPanelId}
          onClick={() => setIsEditingNarration((isOpen) => !isOpen)}
          disabled={isDirty}
          className={`self-start rounded-control text-sm font-medium text-foreground hover:underline disabled:cursor-default disabled:no-underline ${FOCUS_RING}`}
        >
          {messages.audio.editNarration}
        </button>
      )}
      {isNarrationOpen && (
        <div id={narrationPanelId} className="flex flex-col gap-2">
          {!workspace && (
            <label htmlFor={narrationId} className="sr-only">
              {messages.audio.narration}
            </label>
          )}
          <textarea
            id={narrationId}
            value={narration}
            onChange={(event) => onNarrationChange(event.target.value)}
            onBlur={handleBlur}
            disabled={status === "generating" || isConfirmingText}
            rows={3}
            className={`${TEXTAREA_CLASSES} min-h-20`}
          />
          {(isDirty || isSaving) && (
            <div className="flex flex-wrap items-center justify-end gap-2">
              {isSaving && (
                <span role="status" className="mr-auto text-xs text-muted">
                  {messages.common.saving}
                </span>
              )}
              <Button
                size="sm"
                variant="ghost"
                onClick={onDiscardNarration}
                disabled={isSaving}
                data-keeps-draft=""
              >
                {messages.common.discard}
              </Button>
              <Button size="sm" onClick={onSaveNarration} isLoading={isSaving}>
                {isSaving ? messages.common.saving : messages.common.save}
              </Button>
            </div>
          )}
        </div>
      )}
      {needsTextConfirm && (
        <div className="flex flex-wrap items-center gap-2 rounded-control border border-accent bg-accent-surface px-3 py-2 text-sm text-accent-strong">
          <p className="min-w-0 flex-1">{messages.audio.scriptNeedsConfirm}</p>
          <Button
            size="sm"
            variant="primary"
            onClick={onConfirmText}
            isLoading={isConfirmingText}
            data-keeps-draft=""
          >
            {isConfirmingText ? messages.audio.confirmingText : messages.audio.confirmText}
          </Button>
        </div>
      )}
    </div>
  );

  const player = (
    <AudioArea
      scene={scene}
      sceneNumber={sceneNumber}
      canGenerate={canGenerate}
      isRegenerating={isRegenerating}
      onRegenerate={() => onRegenerate()}
      hasWaveform={workspace !== undefined}
    />
  );

  const errorAlert = error !== null && error !== undefined && <ErrorAlert error={error} />;

  const reasonField = canRegenerate && (
    <RegenerateReasonField
      kind="speech"
      value={reason}
      onChange={setReason}
      isDisabled={!canGenerate || isRegenerating}
    />
  );

  const regenerateButton = canRegenerate && (
    <Button size="sm" onClick={regenerate} isLoading={isRegenerating} disabled={!canGenerate}>
      {isRegenerating ? (
        messages.common.starting
      ) : (
        <PricedLabel label={messages.audio.regenerate} usd={prices?.speech_usd} />
      )}
    </Button>
  );

  // M36: a draft version with a file can go back to review when its inputs are unchanged.
  const reuseButton = status === "draft" && audio?.file_url && !isLocked && (
    <ReuseVersionButton
      projectId={scene.project_id}
      target={{ kind: "audio", sceneId: scene.id }}
      isDisabled={isDirty || isSaving}
    />
  );

  const approveButton = status === "pending_approval" && (
    <Button
      size="sm"
      variant="accent"
      onClick={onApprove}
      data-shortcut="approve"
      isLoading={isApproving}
      disabled={isLocked}
    >
      {isApproving ? messages.audio.approving : messages.audio.approve}
    </Button>
  );

  if (workspace) {
    const heading = messages.scene.heading(sceneNumber);
    const notes: WorkspaceNote[] = [];
    if (status === "draft" && audio?.file_url) {
      notes.push({ text: messages.audio.staleHint, isWarning: true });
    }
    if (!isScriptApproved && !needsTextConfirm) {
      notes.push({ text: messages.audio.needsApprovedScript, isWarning: true });
    }
    const image = scene.current_image;
    return (
      <>
        <WorkspaceCentre
          heading={heading}
          toolbar={workspace.toolbar}
          notices={workspace.notices}
          lanes={workspace.args.lanes}
        >
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
            <div
              className={`${aspectRatio === "9:16" ? "aspect-[9/16] w-40" : "aspect-video w-full max-w-md"} mx-auto overflow-hidden rounded-control bg-media`}
            >
              {image?.file_url ? (
                <MediaImage
                  fileUrl={image.file_url}
                  alt={messages.audio.thumbnail(sceneNumber)}
                  sizes="448px"
                  className="size-full object-cover"
                />
              ) : (
                <div className="flex size-full items-center justify-center text-xs text-media-foreground/60">
                  {messages.audio.noImage}
                </div>
              )}
            </div>
            <div ref={viewerRef} data-workspace-viewer="">
              {player}
            </div>
            <SpeechReviewNotes audio={audio} />
            {narrationBlock}
          </div>
        </WorkspaceCentre>
        <WorkspaceInspector
          title={heading}
          status={status && <StatusBadge status={status} />}
          tab={workspace.args.tab}
          onTabChange={workspace.args.onTabChange}
          tabs={[
            {
              id: "versions",
              label: messages.workspace.tabs.versions,
              badge: <VersionBadge version={audio?.version} />,
              content: (
                <SceneAudioVersions
                  scene={scene}
                  isDisabled={isLocked || status === "generating"}
                  onInvalidations={workspace.onInvalidations}
                />
              ),
            },
            {
              id: "notes",
              label: messages.workspace.tabs.notes,
              badge: <WarningBadge count={notes.filter((note) => note.isWarning).length} />,
              content: <WorkspaceNotes notes={notes} />,
            },
          ]}
          footer={
            <>
              {errorAlert}
              {reasonField}
              <div className="flex flex-wrap items-center justify-end gap-2">
                {workspace.footerExtra}
                {reuseButton}
                {regenerateButton}
                {approveButton}
              </div>
            </>
          }
        />
        <ConfirmDialog
          isOpen={isConfirmingRegenerate}
          title={messages.workspace.audioRegenerateTitle(sceneNumber)}
          confirmLabel={
            <PricedLabel label={messages.workspace.regenerate} usd={prices?.speech_usd} />
          }
          isConfirming={isRegenerating}
          onConfirm={() => {
            setIsConfirmingRegenerate(false);
            regenerate();
          }}
          onCancel={() => setIsConfirmingRegenerate(false)}
        >
          <p>{messages.workspace.audioRegenerateBody}</p>
        </ConfirmDialog>
      </>
    );
  }

  return (
    <section
      className={`border-y border-l-4 border-l-transparent transition-colors ${
        isPlaying ? "bg-accent-surface/30 ring-2 ring-focus" : ""
      } ${needsAttention ? "border-l-accent" : ""}`}
    >
      <article
        ref={rowRef}
        aria-labelledby={headingId}
        aria-current={isPlaying ? "true" : undefined}
        data-scene-card=""
        tabIndex={-1}
        className="flex flex-col gap-4 rounded-card p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus sm:flex-row"
      >
        <Thumbnail scene={scene} sceneNumber={sceneNumber} aspectRatio={aspectRatio} />

        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <header className="flex flex-wrap items-center gap-2">
            <h3 id={headingId} className="text-base font-semibold">
              {messages.scene.heading(sceneNumber)}
            </h3>
            {status && <StatusBadge status={status} />}
            {isPlaying && <Badge tone="accent">{messages.audio.nowPlaying}</Badge>}
          </header>

          {narrationBlock}
          {player}

          {status === "draft" && audio?.file_url && (
            <p className="text-xs text-accent-strong">{messages.audio.staleHint}</p>
          )}
          <SpeechReviewNotes audio={audio} />
          {!isScriptApproved && !needsTextConfirm && (
            <p className="text-xs text-muted">{messages.audio.needsApprovedScript}</p>
          )}

          {errorAlert}
          {reasonField}

          <footer className="flex flex-wrap items-center justify-end gap-2">
            {reuseButton}
            {regenerateButton}
            {approveButton}
          </footer>
        </div>
      </article>
    </section>
  );
}

function Thumbnail({
  scene,
  sceneNumber,
  aspectRatio,
}: {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
}) {
  const messages = useMessages();
  const image = scene.current_image;
  const frameClasses = `${THUMBNAIL_CLASSES[aspectRatio]} shrink-0 self-start overflow-hidden rounded-control bg-surface-subtle`;
  if (!image?.file_url) {
    return (
      <div className={`${frameClasses} flex items-center justify-center text-xs text-muted`}>
        {messages.audio.noImage}
      </div>
    );
  }
  return (
    <div className={frameClasses}>
      <MediaImage
        fileUrl={image.file_url}
        alt={messages.audio.thumbnail(sceneNumber)}
        sizes="128px"
        isThumbnail
        className="size-full object-cover"
      />
    </div>
  );
}

interface AudioAreaProps {
  scene: SceneRead;
  sceneNumber: number;
  canGenerate: boolean;
  isRegenerating: boolean;
  onRegenerate: () => void;
  /** M36: the workspace's player draws the speech's waveform (click to seek). */
  hasWaveform: boolean;
}

function AudioArea({
  scene,
  sceneNumber,
  canGenerate,
  isRegenerating,
  onRegenerate,
  hasWaveform,
}: AudioAreaProps) {
  const messages = useMessages();
  const audio = scene.current_audio;
  const boxClasses = "flex flex-wrap items-center gap-3 rounded-control px-3 py-2 text-sm";

  if (audio?.status === "generating") {
    return (
      <div
        role="status"
        className={`${boxClasses} animate-pulse bg-surface-subtle text-muted-strong`}
      >
        <Spinner />
        {messages.audio.generating}
      </div>
    );
  }
  if (audio?.status === "failed") {
    return (
      <div role="alert" className={`${boxClasses} bg-danger-surface text-danger-strong`}>
        <div className="min-w-0 flex-1">
          <p className="font-semibold">{messages.audio.failedTitle}</p>
          <p className="text-xs break-words">{messages.audio.failedReason(audio.error_message)}</p>
          <LimitHint errorMessage={audio.error_message} />
        </div>
        <Button size="sm" onClick={onRegenerate} isLoading={isRegenerating} disabled={!canGenerate}>
          {messages.common.retry}
        </Button>
      </div>
    );
  }
  if (audio?.file_url) {
    return (
      <SpeechPlayer
        fileUrl={audio.file_url}
        label={messages.audio.player(sceneNumber)}
        durationMs={audio.duration_ms}
        isDraft={audio.status === "draft"}
        hasWaveform={hasWaveform}
      />
    );
  }
  return (
    <div className={`${boxClasses} border-2 border-border border-dashed text-muted`}>
      <span className="flex-1">{messages.audio.empty}</span>
      <Button size="sm" onClick={onRegenerate} isLoading={isRegenerating} disabled={!canGenerate}>
        {isRegenerating ? messages.common.starting : messages.audio.generate}
      </Button>
    </div>
  );
}

/** M36: every audio version of the scene, each playable, "Use this version" on older ones. */
function SceneAudioVersions({
  scene,
  isDisabled,
  onInvalidations,
}: {
  scene: SceneRead;
  isDisabled: boolean;
  onInvalidations?: (items: InvalidationRead[]) => void;
}) {
  const versions = useSceneAudioVersions(scene.id, true);
  const restore = useRestoreSceneAudio(scene.project_id);
  return (
    <MediaVersionList
      kind="audio"
      versions={versions}
      restoringId={restore.isPending ? restore.variables.assetId : null}
      restoreError={restore.error}
      onDismissError={() => restore.reset()}
      isDisabled={isDisabled}
      onRestore={(assetId) =>
        restore.mutate(
          { sceneId: scene.id, assetId },
          { onSuccess: (result) => onInvalidations?.(result.invalidations) },
        )
      }
    />
  );
}

/**
 * M36: a speech file's player: its waveform (drawn by the browser; click to jump there)
 * over the native controls, and its length.
 */
export function SpeechPlayer({
  fileUrl,
  label,
  durationMs,
  isDraft,
  hasWaveform,
}: {
  fileUrl: string;
  label: string;
  durationMs: number | null;
  isDraft: boolean;
  hasWaveform: boolean;
}) {
  const messages = useMessages();
  const audioRef = useRef<HTMLAudioElement>(null);
  const [played, setPlayed] = useState(0);

  function track(element: HTMLAudioElement) {
    setPlayed(playedFraction(element.currentTime, element.duration));
  }

  function seek(fraction: number) {
    const element = audioRef.current;
    if (element && Number.isFinite(element.duration)) {
      element.currentTime = fraction * element.duration;
      track(element);
    }
  }

  return (
    <div className={`flex flex-col gap-2 ${isDraft ? "opacity-60" : ""}`}>
      {hasWaveform && <SpeechWaveform fileUrl={fileUrl} played={played} onSeek={seek} />}
      <div className="flex flex-wrap items-center gap-3">
        <audio
          ref={audioRef}
          controls
          preload="metadata"
          src={mediaUrl(fileUrl)}
          aria-label={label}
          onTimeUpdate={(event) => track(event.currentTarget)}
          onLoadedMetadata={(event) => track(event.currentTarget)}
          className="h-10 min-w-0 flex-1"
        />
        {durationMs !== null && (
          <span className="timecode text-sm text-muted-strong">
            <span className="sr-only">{messages.audio.duration(formatDuration(durationMs))}</span>
            <span aria-hidden="true">{formatDuration(durationMs)}</span>
          </span>
        )}
      </div>
    </div>
  );
}

/** The bars of a speech file; the part played so far in the accent colour. Decorative: the
 * native controls under it are the accessible player. */
function SpeechWaveform({
  fileUrl,
  played,
  onSeek,
}: {
  fileUrl: string;
  played: number;
  onSeek: (fraction: number) => void;
}) {
  const { data: peaks } = useWaveform(fileUrl);
  if (!peaks) {
    return null;
  }
  return (
    <div
      aria-hidden="true"
      data-waveform=""
      onClick={(event) => {
        const box = event.currentTarget.getBoundingClientRect();
        if (box.width > 0) {
          onSeek(Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1));
        }
      }}
      className="flex h-12 cursor-pointer items-center gap-px rounded-control bg-surface-inset px-1"
    >
      {peaks.map((peak, index) => (
        <span
          key={index}
          className={`min-h-0.5 flex-1 rounded-pill ${
            (index + 0.5) / peaks.length <= played ? "bg-primary" : "bg-border-strong"
          }`}
          style={{ height: `${Math.round(peak * 100)}%` }}
        />
      ))}
    </div>
  );
}
