"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useMemo, useState, type FocusEvent, type ReactNode } from "react";

import { AmountText, Price, useCreditText } from "@/components/credits";
import { CharacterRegionsPanel } from "@/components/character-regions-panel";
import { ClipReviewPanel } from "@/components/clip-review-panel";
import { ClipPreviewPlayer } from "@/components/clip-preview-player";
import { RegenerateReasonField } from "@/components/regenerate-reason-field";
import { ReuseVersionButton } from "@/components/reuse-version-button";
import { EndFramePanel } from "@/components/end-frame-panel";
import { ASPECT_LAYOUTS, type AspectRatio } from "@/components/scene-image-card";
import { KEEP_DRAFT_ATTRIBUTE, TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { LimitHint } from "@/components/limit-hint";
import { CancelJobButton } from "@/components/running-jobs-list";
import { StatusBadge } from "@/components/status-badge";
import { VideoPlayer } from "@/components/video-player";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { InfoTip } from "@/components/ui/info-tip";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { UploadButton } from "@/components/upload-button";
import { INPUT_CLASSES } from "@/components/ui/field";
import { useClipContinuation, useClipSound } from "@/hooks/use-animation";
import { useFeature } from "@/hooks/use-platform";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type {
  AmbientMode,
  CharacterRead,
  CharacterRegionEdit,
  ClipSource,
  MouthMotion,
  RegenerateReasonBody,
  SceneClipEstimateRead,
  SceneRead,
  SoundEngineRead,
  VideoProviderName,
} from "@/lib/api-client";
import { listActiveJobs } from "@/lib/api-client";
import {
  clipLengthMs,
  previewPlan,
  type AudioSegment,
  type PreviewAmbience,
} from "@/lib/clip-preview";
import {
  CLIP_SOURCES,
  SPLIT_OFFER_MS,
  clipBlocker,
  clipSplitPoint,
  isAudioDrivenClip,
  isChoosableProblem,
  planLabel,
  sourceOption,
  sourceProblem,
  speechWords,
} from "@/lib/video";
import { queryKeys } from "@/lib/query-keys";
import { showsRegions } from "@/lib/regions";

export interface SceneClipCardProps {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
  /** The plan and cost of a new clip of this scene; null while loading. */
  estimate: SceneClipEstimateRead | null;
  /** What is said in the scene (narration, or the dialogue). */
  speech: string;
  /** The scene's approved audio on its timeline, for "Preview with voiceover"; null without. */
  audioSegments: AudioSegment[] | null;
  /** The ambience the render plays under this scene (kept, and the clip has one), or null. */
  ambience: PreviewAmbience | null;
  /** The project's (series') default, used when the scene has no choice of its own. */
  defaultAmbientMode: AmbientMode;
  /** The project's (series') mouth setting: talking lips made Veo add voices of its own. */
  mouthMotion: MouthMotion;
  /** An episode scene: lip-sync follows the one speaking character in the image. */
  isEpisode?: boolean;
  isSavingAmbience: boolean;
  isRestoringAmbience: boolean;
  motionPrompt: string;
  /** A motion prompt is being written for this scene. */
  isWritingPrompt?: boolean;
  /** Nothing blocks writing this scene's prompt again (no unsaved edit, no prompt job). */
  canRewritePrompt?: boolean;
  /** Writes this scene's motion prompt again from its image. */
  onRewritePrompt?: () => void;
  /** M33: writes it again to avoid what the clip check found (asks first). */
  onFixPrompt?: () => void;
  isDirty: boolean;
  isSaving: boolean;
  isApproving: boolean;
  isGenerating: boolean;
  /** Clip actions are blocked, e.g. the project is back at an earlier stage. */
  isLocked: boolean;
  error: unknown;
  versionHistory?: ReactNode;
  onPromptChange: (value: string) => void;
  onSavePrompt: () => void;
  onDiscardPrompt: () => void;
  onApprove: () => void;
  /** M33: a regeneration may carry the reason the user picked (added to the prompt). */
  onGenerate: (reason?: RegenerateReasonBody) => void;
  onAmbientModeChange: (mode: AmbientMode | null) => void;
  onRestoreAmbience: () => void;
  /** A failed clip keeps its finished segments; only the rest is made, at the price shown. */
  onContinue?: (expectedCostUsd: number) => void;
  isContinuing?: boolean;
  isSavingClipSource?: boolean;
  onClipSourceChange?: (source: ClipSource) => void;
  /** Use the user's own video as the clip (a free job checks and converts it). */
  onUpload?: (file: File) => Promise<unknown>;
  /** An episode's cast: the names on the characters' boxes (M26). */
  cast?: readonly CharacterRead[];
  /** The characters of the scene's image are being found. */
  isDetectingRegions?: boolean;
  isSavingRegions?: boolean;
  onDetectRegions?: () => void;
  onSaveRegions?: (regions: CharacterRegionEdit[]) => Promise<unknown>;
  /** M31: the server's clip sound engine; null when it makes none (nothing is shown). */
  soundEngine?: SoundEngineRead | null;
  /** Paid: a sound made from the finished clip, at the price shown. */
  onGenerateSound?: (expectedCostUsd: number) => void;
  isGeneratingSound?: boolean;
  /** M36: split the scene in two (a narration character offset, an episode line index). */
  onSplit?: (at: number) => void;
  isSplitting?: boolean;
}

/**
 * What every part of a clip card works out from its props. The card and the Animation
 * workspace (which lays the same parts out apart) share it.
 */
export function useClipCardModel(card: SceneClipCardProps) {
  const {
    scene,
    estimate,
    motionPrompt,
    audioSegments,
    ambience,
    isLocked,
    isDirty,
    isSaving,
    isGenerating,
  } = card;
  const clip = scene.current_clip;
  const status = clip?.status ?? null;
  const blocker = clipBlocker(scene, estimate);
  const isCamera = scene.clip_source === "camera";
  // Only a failed generated clip with segments may keep the paid ones.
  const continuation = useClipContinuation(
    scene.id,
    clip && status === "failed" && clip.segment_seconds.length > 0 ? clip.id : null,
  );
  // An AI clip is not lip-synced: words of speech move lips out of time with the voices.
  const spokenWords = scene.clip_source === "ai" ? speechWords(motionPrompt) : [];
  const isSpeedFixed = isAudioDrivenClip(clip);
  const cost = estimate?.problem ? null : estimate ? estimate.cost_usd : null;
  const canGenerate =
    !isLocked && !isDirty && !isSaving && blocker === null && cost !== null && !isGenerating;
  const hasClip = clip !== null && status !== "generating";
  const clipMs = clip ? clipLengthMs(clip) : 0;
  const audioKey = JSON.stringify([audioSegments, ambience]);
  // Stable while nothing changes: the player keeps its sync (and position) across renders.
  const preview = useMemo(() => {
    const [segments, kept] = JSON.parse(audioKey) as [
      AudioSegment[] | null,
      PreviewAmbience | null,
    ];
    return segments && segments.length > 0 && clipMs > 0
      ? previewPlan(clipMs, segments, kept, isSpeedFixed)
      : null;
  }, [audioKey, clipMs, isSpeedFixed]);
  const canPreview =
    preview !== null && clip?.file_url != null && status !== "generating" && status !== "failed";
  // M33: why the finished clip is made again (optional), sent with its next regeneration.
  // Kept per clip version, so it is gone once the new version exists.
  const [chosenReason, setChosenReason] = useState<{
    clipId: string;
    reason: RegenerateReasonBody | null;
  } | null>(null);
  const canGiveReason = hasClip && status !== "failed" && !isCamera;
  const reason = canGiveReason && chosenReason?.clipId === clip?.id ? chosenReason.reason : null;
  function setReason(value: RegenerateReasonBody | null) {
    if (clip) {
      setChosenReason({ clipId: clip.id, reason: value });
    }
  }
  return {
    clip,
    status,
    blocker,
    isCamera,
    continuation,
    spokenWords,
    isSpeedFixed,
    cost,
    canGenerate,
    hasClip,
    preview,
    canPreview,
    reason,
    setReason,
    canGiveReason,
  };
}

export type ClipCardModel = ReturnType<typeof useClipCardModel>;

export type PreviewMode = "voiceover" | "clip";

interface ClipPartProps {
  card: SceneClipCardProps;
  model: ClipCardModel;
}

export function SceneClipCard(card: SceneClipCardProps) {
  const { scene, sceneNumber, speech, isDirty, error, versionHistory } = card;
  const messages = useMessages();
  const headingId = useId();
  const model = useClipCardModel(card);
  const { status, blocker } = model;
  const [previewMode, setPreviewMode] = useState<PreviewMode>("voiceover");
  const needsAttention = isDirty || status === "pending_approval";

  return (
    <Card className={`flex w-full flex-col ${needsAttention ? "border-l-4 border-l-accent" : ""}`}>
      <article
        aria-labelledby={headingId}
        data-scene-card=""
        tabIndex={-1}
        className="rounded-card focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus flex flex-1 flex-col gap-3 p-4"
      >
        <header className="flex flex-wrap items-center gap-2">
          <h3 id={headingId} className="text-base font-semibold">
            {messages.clip.heading(sceneNumber)}
          </h3>
          {status && <StatusBadge status={status} />}
        </header>

        <ClipViewer
          card={card}
          model={model}
          previewMode={previewMode}
          onPreviewModeChange={setPreviewMode}
        />
        <ClipAmbienceControls card={card} model={model} />

        {speech && (
          <p className="line-clamp-3 text-sm whitespace-pre-line text-muted-strong">{speech}</p>
        )}

        <ClipPlanFacts card={card} model={model} />
        <ClipSplitOffer card={card} />

        {status === "draft" && scene.current_clip?.file_url && (
          <p className="text-xs text-accent-strong">{messages.clip.staleHint}</p>
        )}
        <ClipReuse card={card} model={model} />

        <ClipReviewForCard card={card} model={model} />
        <ClipSourceField card={card} model={model} />
        <ClipEndFrame card={card} />
        <ClipRegions card={card} model={model} />
        <MotionPromptField card={card} model={model} />

        {blocker !== null && blocker !== "generating" && !card.isLocked && (
          <p className="text-xs text-muted-strong">{messages.clip.blocker[blocker]}</p>
        )}

        {error !== null && error !== undefined && <ErrorAlert error={error} />}
        <ClipRegenerateReason card={card} model={model} />

        <footer className="mt-auto flex flex-wrap items-center justify-end gap-2">
          <ClipActions card={card} model={model} />
        </footer>

        {versionHistory}
      </article>
    </Card>
  );
}

/** M33: the clip check's issues, with "Fix the motion prompt" for a scene that has one. */
export function ClipReviewForCard({ card, model }: ClipPartProps) {
  const hasPrompt = card.scene.clip_source !== "camera";
  return (
    <ClipReviewPanel
      clip={model.clip}
      onFixPrompt={hasPrompt ? card.onFixPrompt : undefined}
      isFixing={card.isWritingPrompt ?? false}
      isFixDisabled={
        card.isLocked || card.canRewritePrompt === false || card.isDirty || card.isSaving
      }
      intruderChoices={{
        scene: card.scene,
        regenerateCostUsd: card.estimate?.cost_usd ?? null,
        onRegenerate: () => card.onGenerate(),
        onCamera: card.onClipSourceChange ? () => card.onClipSourceChange?.("camera") : undefined,
        isDisabled: card.isLocked || card.isGenerating || card.isDirty || card.isSaving,
      }}
    />
  );
}

/** The clip (with the voiceover when it can), what a failed clip may keep, and how the
 * preview relates to the render (unless `hasNotes` is false: the workspace lists it apart).
 * `frameClassName` sizes the frame (the card: its width). */
export function ClipViewer({
  card,
  model,
  previewMode,
  onPreviewModeChange,
  frameClassName,
  hasNotes = true,
}: ClipPartProps & {
  previewMode: PreviewMode;
  onPreviewModeChange: (mode: PreviewMode) => void;
  frameClassName?: string;
  hasNotes?: boolean;
}) {
  const { scene, sceneNumber, aspectRatio, isLocked, isGenerating } = card;
  const { onContinue, isContinuing = false } = card;
  const { clip, status, continuation, preview, canPreview } = model;
  const messages = useMessages();
  const frame = frameClassName ?? ASPECT_LAYOUTS[aspectRatio].frameClassName;

  return (
    <>
      {canPreview && preview && clip?.file_url && previewMode === "voiceover" ? (
        <ClipPreviewPlayer
          clipUrl={clip.file_url}
          plan={preview}
          frameClassName={frame}
          label={messages.clipPreview.playerLabel(sceneNumber, clip.version)}
        />
      ) : (
        <div className={`${frame} overflow-hidden rounded-control`}>
          <ClipFrame scene={scene} sceneNumber={sceneNumber} aspectRatio={aspectRatio} />
        </div>
      )}
      {continuation.data?.can_continue && onContinue && (
        <div className="flex flex-col gap-2 rounded-control border border-border bg-surface-subtle p-3">
          <p className="text-sm">
            <AmountText usd={continuation.data.cost_usd}>
              {(amount) =>
                messages.clip.continueSummary(
                  continuation.data.finished_segments,
                  continuation.data.total_segments,
                  amount,
                )
              }
            </AmountText>
          </p>
          <Button
            size="sm"
            variant="primary"
            onClick={() => onContinue(continuation.data.cost_usd)}
            isLoading={isContinuing}
            disabled={isLocked || isGenerating}
          >
            {isContinuing ? (
              messages.clip.continuing
            ) : (
              <AmountText usd={continuation.data.cost_usd} variant="mono">
                {(amount) => messages.clip.continue(amount)}
              </AmountText>
            )}
          </Button>
        </div>
      )}
      {canPreview && <PreviewModeSwitch mode={previewMode} onChange={onPreviewModeChange} />}
      {hasNotes && clip?.file_url && status !== "generating" && (
        <p className="text-xs text-muted">{previewNote(card, model, previewMode, messages)}</p>
      )}
      {hasNotes && clip?.provider === "placeholder" && clip.file_url && status !== "generating" && (
        <p className="text-xs text-muted-strong">{messages.clip.testClip}</p>
      )}
    </>
  );
}

/** How the preview relates to the render: with the voiceover or silent, and whether the
 * clip's own sound is heard. */
export function previewNote(
  card: SceneClipCardProps,
  model: ClipCardModel,
  previewMode: PreviewMode,
  messages: Messages,
): string {
  const how =
    model.canPreview && previewMode === "voiceover"
      ? messages.clipPreview.matchesRender
      : messages.clipPreview.silentClip;
  const sound = card.ambience
    ? messages.clipPreview.ambienceHeard
    : messages.clipPreview.ambienceNotHeard;
  return `${how} ${sound}`;
}

/** Keep or drop the clip's sound under the voices, restore it, or generate one (M31). */
export function ClipAmbienceControls({ card, model }: ClipPartProps) {
  const {
    scene,
    defaultAmbientMode,
    mouthMotion,
    isLocked,
    isSavingAmbience,
    isRestoringAmbience,
    onAmbientModeChange,
    onRestoreAmbience,
    soundEngine = null,
    onGenerateSound,
    isGeneratingSound = false,
  } = card;
  const { clip, status } = model;
  const messages = useMessages();
  const ambienceId = useId();
  const ambienceHintId = useId();
  if (!clip?.file_url || status === "generating" || status === "failed") {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={ambienceId} className="text-sm font-medium">
        {messages.ambience.label}
      </label>
      <select
        id={ambienceId}
        value={scene.ambient_mode ?? "default"}
        aria-describedby={ambienceHintId}
        disabled={isLocked || isSavingAmbience}
        onChange={(event) => {
          const value = event.target.value;
          onAmbientModeChange(value === "keep" || value === "drop" ? value : null);
        }}
        className={INPUT_CLASSES}
      >
        <option value="default">{messages.ambience.defaultOption(defaultAmbientMode)}</option>
        <option value="keep">{messages.ambience.options.keep}</option>
        <option value="drop">{messages.ambience.options.drop}</option>
      </select>
      <p id={ambienceHintId} className="text-xs text-muted">
        {isSavingAmbience ? messages.ambience.saving : messages.ambience.hint}
      </p>
      {clip.ambience_url !== null &&
        clip.provider === "gemini" &&
        mouthMotion === "talking" &&
        (scene.ambient_mode ?? defaultAmbientMode) === "keep" && (
          <p className="text-xs text-accent-strong">{messages.ambience.talkingVoices}</p>
        )}
      {clip.ambience_url === null && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted-strong">{messages.ambience.none}</span>
          {clip.can_restore_ambience && (
            <Button
              size="sm"
              onClick={onRestoreAmbience}
              isLoading={isRestoringAmbience}
              disabled={isLocked}
              title={messages.ambience.restoreHint}
            >
              {isRestoringAmbience ? messages.ambience.restoring : messages.ambience.restore}
            </Button>
          )}
        </div>
      )}
      {soundEngine && onGenerateSound && (
        <ClipSoundLine
          sceneId={scene.id}
          clipId={clip.id}
          engine={soundEngine}
          hasAmbience={clip.ambience_url !== null}
          isLocked={isLocked}
          isStarting={isGeneratingSound}
          onGenerate={onGenerateSound}
        />
      )}
    </div>
  );
}

/** The plan of a new clip ("7 s + 7 s") and its cost. */
export function ClipPlanFacts({ card, model }: ClipPartProps) {
  const { estimate } = card;
  const messages = useMessages();
  if (!estimate?.segment_seconds.length) {
    return null;
  }
  return (
    <dl className="grid grid-cols-2 gap-2 text-sm">
      <div>
        <dt className="text-xs text-muted">{messages.clip.plan}</dt>
        <dd>{planLabel(estimate.segment_seconds, estimate.slowdown)}</dd>
      </div>
      <div>
        <dt className="text-xs text-muted">{messages.clip.cost}</dt>
        <dd>{model.cost !== null && <Price usd={model.cost} />}</dd>
      </div>
    </dl>
  );
}

/**
 * M36: "Split into two shots" when the planned clip is over 6 s (a shorter Wan clip costs
 * and takes far less); asks first, since the split sends media back for review.
 */
export function ClipSplitOffer({ card }: { card: SceneClipCardProps }) {
  const { estimate, scene, onSplit, isLocked } = card;
  const messages = useMessages();
  const [isConfirming, setIsConfirming] = useState(false);
  const at = clipSplitPoint(scene, card.isEpisode ?? false);
  const neededMs = estimate?.needed_ms ?? null;
  if (!onSplit || isLocked || at === null || neededMs === null || neededMs <= SPLIT_OFFER_MS) {
    return null;
  }
  const isBusy = card.isSplitting ?? false;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-divider px-3 py-2">
      <p className="text-xs text-muted-strong">
        {messages.clip.split.hint(`${(neededMs / 1000).toFixed(1)} s`)}
      </p>
      <Button
        variant="secondary"
        size="sm"
        disabled={isBusy || scene.current_clip?.status === "generating"}
        onClick={() => setIsConfirming(true)}
      >
        {messages.clip.split.button}
      </Button>
      <ConfirmDialog
        isOpen={isConfirming}
        title={messages.clip.split.title}
        confirmLabel={messages.clip.split.confirm}
        isConfirming={isBusy}
        onConfirm={() => {
          onSplit(at);
          setIsConfirming(false);
        }}
        onCancel={() => setIsConfirming(false)}
      >
        <p>{messages.clip.split.body}</p>
      </ConfirmDialog>
    </div>
  );
}

/** AI video, lip-sync, or a camera move, each with its engine and cost or why not. */
export function ClipSourceField({ card, model }: ClipPartProps) {
  const creditText = useCreditText();
  const {
    scene,
    estimate,
    isLocked,
    isEpisode = false,
    isSavingClipSource = false,
    onClipSourceChange,
  } = card;
  const { status, isCamera } = model;
  const messages = useMessages();
  const hasLipSync = useFeature("lip_sync");
  if (!onClipSourceChange) {
    return null;
  }
  // M36: the chosen source's help as an "i" next to the legend, not a paragraph.
  const sourceHint = isCamera
    ? messages.clipSource.cameraHint
    : scene.clip_source === "lip_sync"
      ? isEpisode
        ? messages.clipSource.lipSyncHintEpisode
        : messages.clipSource.lipSyncHintNarration
      : null;
  return (
    <fieldset
      className="@container flex flex-col gap-2"
      disabled={isLocked || isSavingClipSource || status === "generating"}
    >
      <legend className="mb-2 flex items-center gap-1 text-sm font-medium">
        {messages.clipSource.label}
        {sourceHint !== null && <InfoTip text={sourceHint} />}
      </legend>
      <div className="grid gap-2 @md:grid-cols-3">
        {CLIP_SOURCES.map((source) => {
          const option = sourceOption(estimate, source);
          const problem =
            source === "lip_sync" && !hasLipSync ? "feature_disabled" : sourceProblem(option);
          const isChosen = scene.clip_source === source;
          // Lip-sync without the characters' boxes can be chosen: they are found then.
          const isBlocked = problem !== null && !isChoosableProblem(problem);
          return (
            <label
              key={source}
              className="flex min-h-10 cursor-pointer items-start gap-2 rounded-control border border-border px-3 py-2 text-sm has-checked:border-foreground/60 has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60"
            >
              <input
                type="radio"
                name={`clip-source-${scene.id}`}
                value={source}
                checked={isChosen}
                // The chosen source stays shown even when it can no longer be used.
                disabled={isBlocked && !isChosen}
                onChange={() => onClipSourceChange(source)}
                className="mt-0.5 size-4 shrink-0 accent-foreground"
              />
              <span className="flex min-w-0 flex-col">
                <span>{messages.clipSource[source]}</span>
                {option && (
                  <span className="text-xs text-muted">
                    {isBlocked
                      ? messages.clipSource.problems[problem]
                      : sourceCostLabel(option.cost_usd, option.provider, messages, creditText)}
                  </span>
                )}
                {problem !== null && !isBlocked && (
                  <span className="text-xs text-muted-strong">
                    {messages.clipSource.problems[problem]}
                  </span>
                )}
              </span>
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

/** M33: the end frame an AI clip may end on (shown for AI clips only). */
export function ClipEndFrame({ card }: { card: SceneClipCardProps }) {
  if (!card.onClipSourceChange) {
    return null;
  }
  return (
    <EndFramePanel
      scene={card.scene}
      sceneNumber={card.sceneNumber}
      estimate={card.estimate}
      aspectRatio={card.aspectRatio}
      isLocked={card.isLocked}
    />
  );
}

/** The characters' boxes on the scene image (M26), when lip-sync may need them. */
export function ClipRegions({ card, model }: ClipPartProps) {
  const {
    scene,
    sceneNumber,
    aspectRatio,
    estimate,
    isLocked,
    isEpisode = false,
    cast = [],
    isDetectingRegions = false,
    isSavingRegions = false,
    onDetectRegions,
    onSaveRegions,
  } = card;
  const { clip, status } = model;
  if (
    !showsRegions(scene, isEpisode, sourceOption(estimate, "lip_sync")) ||
    !onDetectRegions ||
    !onSaveRegions
  ) {
    return null;
  }
  return (
    <CharacterRegionsPanel
      scene={scene}
      sceneNumber={sceneNumber}
      cast={cast}
      isLipSync={scene.clip_source === "lip_sync"}
      imageSizes={ASPECT_LAYOUTS[aspectRatio].sizes}
      isDetecting={isDetectingRegions}
      isSaving={isSavingRegions}
      isLocked={isLocked || status === "generating"}
      hasFinishedClip={
        isAudioDrivenClip(clip) && (status === "approved" || status === "pending_approval")
      }
      onDetect={onDetectRegions}
      onSave={onSaveRegions}
    />
  );
}

/** The motion prompt: edit, save on blur, rewrite from the image. Hidden for camera moves. */
export function MotionPromptField({ card, model }: ClipPartProps) {
  const {
    scene,
    motionPrompt,
    isWritingPrompt = false,
    canRewritePrompt = true,
    onRewritePrompt,
    isDirty,
    isSaving,
    isLocked,
    onPromptChange,
    onSavePrompt,
    onDiscardPrompt,
  } = card;
  const { status, isCamera, spokenWords } = model;
  const messages = useMessages();
  const promptId = useId();
  const promptHintId = useId();

  function handleBlur(event: FocusEvent<HTMLTextAreaElement>) {
    const next = event.relatedTarget;
    if (next instanceof HTMLElement && next.closest(`[${KEEP_DRAFT_ATTRIBUTE}]`)) {
      return;
    }
    if (isDirty) {
      onSavePrompt();
    }
  }

  return (
    <div className={`flex flex-col gap-2 ${isCamera ? "hidden" : ""}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={promptId} className="text-sm font-medium">
          {messages.clip.motionPrompt}
        </label>
        {onRewritePrompt && scene.current_image?.status === "approved" && !isLocked && (
          <Button
            size="sm"
            variant="ghost"
            onClick={onRewritePrompt}
            isLoading={isWritingPrompt}
            disabled={!canRewritePrompt || isDirty || isSaving || status === "generating"}
            title={messages.animation.promptsHint}
          >
            {isWritingPrompt ? messages.clip.rewritingPrompt : messages.clip.rewritePrompt}
          </Button>
        )}
      </div>
      <textarea
        id={promptId}
        value={motionPrompt}
        placeholder={messages.clip.motionPromptEmpty}
        aria-describedby={promptHintId}
        onChange={(event) => onPromptChange(event.target.value)}
        onBlur={handleBlur}
        disabled={isLocked || status === "generating" || isWritingPrompt}
        rows={3}
        className={`${TEXTAREA_CLASSES} min-h-20`}
      />
      <p id={promptHintId} className="text-xs text-muted">
        {messages.clip.motionPromptHint}
      </p>
      {spokenWords.length > 0 && (
        <p className="text-xs text-accent-strong">
          {messages.clip.speechInPrompt(spokenWords.join(", "))}
        </p>
      )}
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
            onClick={onDiscardPrompt}
            disabled={isSaving}
            data-keeps-draft=""
          >
            {messages.common.discard}
          </Button>
          <Button size="sm" onClick={onSavePrompt} isLoading={isSaving}>
            {isSaving ? messages.common.saving : messages.common.save}
          </Button>
        </div>
      )}
    </div>
  );
}

/** The user's own video as the clip (a free job checks and converts it). */
export function ClipUploadButton({ card, model }: ClipPartProps) {
  const { isLocked, onUpload } = card;
  const { status, blocker } = model;
  const messages = useMessages();
  if (!onUpload || status === "generating") {
    return null;
  }
  return (
    <UploadButton
      label={messages.ownMedia.uploadVideo}
      busyLabel={messages.ownMedia.uploading}
      accept="video/mp4,video/quicktime,video/webm,video/*"
      isDisabled={isLocked || blocker === "image" || blocker === "audio"}
      onFile={onUpload}
    />
  );
}

/** M36: "Use this version again" for a draft current clip with a file. */
export function ClipReuse({ card, model }: ClipPartProps) {
  const { scene } = card;
  if (model.status !== "draft" || !model.clip?.file_url || card.isLocked) {
    return null;
  }
  return (
    <div className="flex justify-end">
      <ReuseVersionButton
        projectId={scene.project_id}
        target={{ kind: "clip", sceneId: scene.id }}
        isDisabled={card.isDirty || card.isSaving || card.isGenerating}
      />
    </div>
  );
}

/** M33: "Why regenerate?" for a finished AI or lip-sync clip. */
export function ClipRegenerateReason({ card, model }: ClipPartProps) {
  if (!model.canGiveReason || model.cost === null) {
    return null;
  }
  return (
    <RegenerateReasonField
      kind="clip"
      value={model.reason}
      onChange={model.setReason}
      isDisabled={!model.canGenerate || card.isGenerating}
    />
  );
}

/** Upload a clip (unless `withUpload` is false), (re)generate it at the price shown,
 * approve it. */
export function ClipActions({
  card,
  model,
  withUpload = true,
}: ClipPartProps & { withUpload?: boolean }) {
  const { isGenerating, isApproving, isLocked, onApprove, onGenerate } = card;
  const { status, cost, canGenerate, hasClip, isCamera, reason } = model;
  const messages = useMessages();
  return (
    <>
      {status === "generating" && <ClipCancel scene={card.scene} />}
      {withUpload && <ClipUploadButton card={card} model={model} />}
      {status !== "generating" && cost !== null && (
        <Button
          size="sm"
          variant={hasClip && status !== "failed" ? "secondary" : "primary"}
          onClick={() => onGenerate(reason ?? undefined)}
          isLoading={isGenerating}
          disabled={!canGenerate}
          title={hasClip && !isCamera ? messages.clip.regenerateHint : undefined}
          data-shortcut="regenerate"
        >
          {isGenerating ? (
            messages.common.starting
          ) : isCamera ? (
            hasClip ? (
              messages.clipSource.remake
            ) : (
              messages.clipSource.make
            )
          ) : hasClip ? (
            <AmountText usd={cost ?? 0} variant="mono">
              {(amount) => messages.clip.regenerate(amount)}
            </AmountText>
          ) : (
            <AmountText usd={cost ?? 0} variant="mono">
              {(amount) => messages.clip.generate(amount)}
            </AmountText>
          )}
        </Button>
      )}
      {status === "pending_approval" && (
        <Button
          size="sm"
          variant="accent"
          onClick={onApprove}
          data-shortcut="approve"
          isLoading={isApproving}
          disabled={isLocked}
        >
          {isApproving ? messages.clip.approving : messages.clip.approve}
        </Button>
      )}
    </>
  );
}

/** M36: cancel the clip being made: its queued `generate_clip` job (shown while it waits;
 * nothing while a handler runs it). */
function ClipCancel({ scene }: { scene: SceneRead }) {
  const { data: activeJobs } = useQuery({
    queryKey: queryKeys.activeJobs(scene.project_id),
    queryFn: () => listActiveJobs(scene.project_id),
    staleTime: 2000,
  });
  const job = activeJobs?.find(
    (item) => item.job_type === "generate_clip" && item.target_id === scene.current_clip?.id,
  );
  if (!job) {
    return null;
  }
  return <CancelJobButton job={job} isCancelRequested={job.payload.cancel_requested === true} />;
}

const PREVIEW_MODES: readonly PreviewMode[] = ["voiceover", "clip"];

/** M31: "Generate sound" for a finished clip, its price, the job making it, or why not. */
function ClipSoundLine({
  sceneId,
  clipId,
  engine,
  hasAmbience,
  isLocked,
  isStarting,
  onGenerate,
}: {
  sceneId: string;
  clipId: string;
  engine: SoundEngineRead;
  hasAmbience: boolean;
  isLocked: boolean;
  isStarting: boolean;
  onGenerate: (expectedCostUsd: number) => void;
}) {
  const messages = useMessages();
  const text = messages.clipSound;
  const sound = useClipSound(sceneId, clipId);
  const data = sound.data;
  if (!data) {
    return null;
  }
  const job = data.latest_job;
  if (job?.status === "queued" || job?.status === "running") {
    return (
      <p role="status" className="flex items-center gap-2 text-xs text-muted-strong">
        <Spinner />
        {text.making}
      </p>
    );
  }
  const problem =
    data.problem === "engine_not_allowed" ||
    data.problem === "engine_not_configured" ||
    data.problem === "too_long" ||
    data.problem === "no_prompt"
      ? text.problems[data.problem]
      : null;
  const cost = (render: (amount: string) => string) =>
    data.cost_usd === 0 ? (
      render(messages.clipSource.free)
    ) : (
      <AmountText usd={data.cost_usd} variant="mono">
        {render}
      </AmountText>
    );
  return (
    <div className="flex flex-col gap-2">
      {job?.status === "failed" && job.error_message && (
        <p className="text-xs text-danger-strong">{text.failed(job.error_message)}</p>
      )}
      {problem ? (
        <p className="text-xs text-muted-strong">{problem}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            onClick={() => onGenerate(data.cost_usd)}
            isLoading={isStarting}
            disabled={isLocked || !data.can_generate}
          >
            {isStarting
              ? text.generating
              : hasAmbience
                ? cost(text.generateAgain)
                : cost(text.generate)}
          </Button>
          <span className="text-xs text-muted">
            {engine.provider === "elevenlabs_sfx" ? text.hintFromDescription : text.hint}
          </span>
        </div>
      )}
      {!engine.is_commercial_use_allowed && (
        <p className="text-xs font-medium text-accent-strong">{text.nonCommercial}</p>
      )}
    </div>
  );
}

function PreviewModeSwitch({
  mode,
  onChange,
}: {
  mode: PreviewMode;
  onChange: (mode: PreviewMode) => void;
}) {
  const messages = useMessages();
  return (
    <div role="group" aria-label={messages.clipPreview.modeLabel} className="flex gap-1">
      {PREVIEW_MODES.map((item) => (
        <Button
          key={item}
          size="sm"
          variant={item === mode ? "secondary" : "ghost"}
          aria-pressed={item === mode}
          onClick={() => onChange(item)}
        >
          {messages.clipPreview.modes[item]}
        </Button>
      ))}
    </div>
  );
}

function ClipFrame({
  scene,
  sceneNumber,
  aspectRatio,
}: {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
}) {
  const messages = useMessages();
  const clip = scene.current_clip;
  const image = scene.current_image;
  const placeholderClasses =
    "flex size-full flex-col items-center justify-center gap-2 p-4 text-center text-sm";

  if (clip?.status === "generating") {
    return (
      <div
        role="status"
        className={`${placeholderClasses} animate-pulse bg-surface-subtle text-muted-strong`}
      >
        <Spinner />
        <span>{messages.clip.generating}</span>
        <span className="text-xs">{messages.clip.generatingHint}</span>
      </div>
    );
  }
  if (clip?.status === "failed") {
    return (
      <div role="alert" className={`${placeholderClasses} bg-danger-surface text-danger-strong`}>
        <p className="font-semibold">{messages.clip.failedTitle}</p>
        <p className="line-clamp-4 text-xs break-words">
          {messages.clip.failedReason(clip.error_message)}
        </p>
        <LimitHint errorMessage={clip.error_message} />
      </div>
    );
  }
  if (clip?.file_url) {
    return (
      <VideoPlayer
        fileUrl={clip.file_url}
        aspectRatio={aspectRatio}
        label={messages.clip.playerLabel(sceneNumber, clip.version)}
      />
    );
  }
  if (image?.file_url) {
    return (
      <div className="relative size-full bg-surface-subtle">
        <MediaImage
          fileUrl={image.file_url}
          alt={messages.clip.imageAlt(sceneNumber)}
          sizes={ASPECT_LAYOUTS[aspectRatio].sizes}
          className="size-full object-cover opacity-70"
        />
        <span className="absolute inset-x-0 bottom-0 bg-media/50 px-2 py-1 text-center text-xs text-media-foreground">
          {messages.clip.empty}
        </span>
      </div>
    );
  }
  return (
    <div className={`${placeholderClasses} border-2 border-dashed`}>{messages.clip.empty}</div>
  );
}

/** "Wan · 60 credits", or "server · free"; the cost alone when the provider is not known. */
function sourceCostLabel(
  costUsd: number | null,
  provider: VideoProviderName | null,
  messages: Messages,
  creditText: (usd: number) => string,
): string {
  const cost =
    costUsd === null ? "" : costUsd === 0 ? messages.clipSource.free : creditText(costUsd);
  const name = provider === null ? "" : messages.clipSource.providers[provider];
  return [name, cost].filter(Boolean).join(" · ");
}
