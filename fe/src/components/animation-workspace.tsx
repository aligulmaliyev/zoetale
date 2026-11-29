"use client";

import { useRef, useState, type ReactNode } from "react";

import {
  ClipActions,
  ClipAmbienceControls,
  ClipPlanFacts,
  ClipSplitOffer,
  ClipEndFrame,
  ClipRegenerateReason,
  ClipReuse,
  ClipReviewForCard,
  ClipRegions,
  ClipSourceField,
  ClipUploadButton,
  ClipViewer,
  MotionPromptField,
  previewNote,
  useClipCardModel,
  type ClipCardModel,
  type PreviewMode,
  type SceneClipCardProps,
} from "@/components/scene-clip-card";
import {
  RowMeta,
  StageWorkspace,
  VersionBadge,
  WarningBadge,
  WorkspaceCentre,
  WorkspaceInspector,
  WorkspaceNotes,
  assetTone,
  useWorkspaceKeys,
  type WorkspaceNote,
  type WorkspaceSceneArgs,
} from "@/components/stage-workspace";
import { AmountText, Price } from "@/components/credits";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import type { ClipEstimateRead, ProjectRead, SceneRead } from "@/lib/api-client";
import { sceneEstimate } from "@/lib/video";

export interface AnimationWorkspaceProps {
  project: ProjectRead;
  /** Everything a scene's clip parts need (the same props as its card). */
  cardProps: (scene: SceneRead, index: number) => SceneClipCardProps;
  /** The plan of a new clip of every scene (lengths and costs), while loading undefined. */
  estimate: ClipEstimateRead | undefined;
  activeJobCount: number;
  /** Above the viewer: the engine, its price, and Continue. */
  toolbar: ReactNode;
  /** Alerts for the whole stage (errors, invalidations, test mode). */
  notices: ReactNode;
  /** Under the scene list: the estimate and the actions on every scene. */
  sceneActions: ReactNode;
  /** In the status bar: this project's running job, its queue position and ETA. */
  statusExtra?: ReactNode;
}

/**
 * The Animation stage on wide screens (the shared workspace frame): the selected clip in the
 * middle, its settings on the right (Clip, Audio, Versions, Notes) with Regenerate and
 * Approve always in reach. Keys: J / K scenes, A approve, R regenerate (asks with the price),
 * Space play.
 */
export function AnimationWorkspace({
  project,
  cardProps,
  estimate,
  activeJobCount,
  toolbar,
  notices,
  sceneActions,
  statusExtra,
}: AnimationWorkspaceProps) {
  const messages = useMessages();
  return (
    <StageWorkspace
      project={project}
      tones={project.scenes.map((scene) => assetTone(scene.current_clip))}
      noneLabel={messages.workspace.noClip}
      row={(scene, index, durationMs) => {
        const costUsd = sceneEstimate(estimate, scene.id)?.cost_usd ?? null;
        return {
          text: cardProps(scene, index).speech,
          meta: (
            <RowMeta
              label={messages.clipSource[scene.clip_source]}
              durationMs={durationMs}
              version={scene.current_clip?.version}
            />
          ),
          trailing: costUsd !== null && (
            <span className="timecode text-2xs text-faint">
              {costUsd === 0 ? messages.clipSource.free : <Price usd={costUsd} size="sm" />}
            </span>
          ),
        };
      }}
      sceneActions={sceneActions}
      actionsLabel={messages.workspace.stageActions}
      activeJobCount={activeJobCount}
      statusExtra={statusExtra}
      keysHint={messages.workspace.keysHint}
      neededMs={(sceneId) => sceneEstimate(estimate, sceneId)?.needed_ms ?? null}
      renderScene={(args) => (
        <SelectedClip
          key={args.scene.id}
          args={args}
          card={cardProps(args.scene, args.index)}
          toolbar={toolbar}
          notices={notices}
        />
      )}
    />
  );
}

/** The selected scene: its clip in the middle, its settings on the right. */
function SelectedClip({
  args,
  card,
  toolbar,
  notices,
}: {
  args: WorkspaceSceneArgs;
  card: SceneClipCardProps;
  toolbar: ReactNode;
  notices: ReactNode;
}) {
  const messages = useMessages();
  const model = useClipCardModel(card);
  const [previewMode, setPreviewMode] = useState<PreviewMode>("voiceover");
  const [isConfirmingRegenerate, setIsConfirmingRegenerate] = useState(false);
  const viewerRef = useRef<HTMLDivElement>(null);
  const isPortrait = card.aspectRatio === "9:16";
  const notes = sceneNotes(card, model, previewMode, messages);
  const { status } = model;
  const reviewIssueCount =
    status === "pending_approval" ? (model.clip?.review?.issues.length ?? 0) : 0;

  useWorkspaceKeys({
    isActive: args.isSelected,
    onMove: args.selectOffset,
    onApprove: () => {
      if (status === "pending_approval" && !card.isLocked && !card.isApproving) {
        card.onApprove();
      }
    },
    onRegenerate: () => {
      if (model.canGenerate) {
        setIsConfirmingRegenerate(true);
      }
    },
    viewerRef,
  });

  return (
    <>
      <WorkspaceCentre
        heading={messages.clip.heading(card.sceneNumber)}
        toolbar={toolbar}
        notices={notices}
        lanes={args.lanes}
      >
        <div
          ref={viewerRef}
          data-workspace-viewer=""
          className={`mx-auto flex flex-col gap-2 ${isPortrait ? "viewer-portrait" : "viewer-landscape"}`}
        >
          <ClipViewer
            card={card}
            model={model}
            previewMode={previewMode}
            onPreviewModeChange={setPreviewMode}
            hasNotes={false}
          />
        </div>
      </WorkspaceCentre>

      <WorkspaceInspector
        title={messages.clip.heading(card.sceneNumber)}
        subtitle={messages.clipSource[card.scene.clip_source]}
        status={status && <StatusBadge status={status} />}
        tab={args.tab}
        onTabChange={args.onTabChange}
        tabs={[
          {
            id: "clip",
            label: messages.workspace.tabs.clip,
            content: (
              <>
                <ClipSourceField card={card} model={model} />
                <ClipEndFrame card={card} />
                <div className="flex justify-start empty:hidden">
                  <ClipUploadButton card={card} model={model} />
                </div>
                <ClipRegions card={card} model={model} />
                <MotionPromptField card={card} model={model} />
                <ClipPlanFacts card={card} model={model} />
                <ClipSplitOffer card={card} />
              </>
            ),
          },
          {
            id: "audio",
            label: messages.workspace.tabs.audio,
            content: (
              <>
                <div className="flex flex-col gap-2">
                  <h3 className="text-sm font-medium">{messages.workspace.speech}</h3>
                  <p className="text-sm whitespace-pre-line text-muted-strong">
                    {card.speech || messages.workspace.noSpeech}
                  </p>
                </div>
                {model.clip?.file_url && status !== "generating" && status !== "failed" ? (
                  <ClipAmbienceControls card={card} model={model} />
                ) : (
                  <p className="text-xs text-muted">{messages.workspace.noAmbience}</p>
                )}
              </>
            ),
          },
          {
            id: "versions",
            label: messages.workspace.tabs.versions,
            badge: <VersionBadge version={card.scene.current_clip?.version} />,
            content: card.versionHistory,
          },
          {
            id: "notes",
            label: messages.workspace.tabs.notes,
            badge: (
              <WarningBadge
                count={notes.filter((note) => note.isWarning).length + reviewIssueCount}
              />
            ),
            content: (
              <div className="flex flex-col gap-3">
                <ClipReviewForCard card={card} model={model} />
                {(notes.length > 0 || reviewIssueCount === 0) && <WorkspaceNotes notes={notes} />}
              </div>
            ),
          },
        ]}
        footer={
          <>
            {card.error !== null && card.error !== undefined && <ErrorAlert error={card.error} />}
            <ClipRegenerateReason card={card} model={model} />
            <ClipReuse card={card} model={model} />
            <div className="flex flex-wrap items-center justify-end gap-2">
              <ClipActionsWithConfirm
                card={card}
                model={model}
                onRegenerate={() => setIsConfirmingRegenerate(true)}
              />
            </div>
          </>
        }
      />

      {model.cost !== null && (
        <ConfirmDialog
          isOpen={isConfirmingRegenerate}
          title={messages.workspace.regenerateTitle(card.sceneNumber)}
          confirmLabel={
            <AmountText usd={model.cost} variant="mono">
              {(amount) => messages.workspace.regenerateConfirm(amount)}
            </AmountText>
          }
          isConfirming={card.isGenerating}
          onConfirm={() => {
            setIsConfirmingRegenerate(false);
            card.onGenerate(model.reason ?? undefined);
          }}
          onCancel={() => setIsConfirmingRegenerate(false)}
        >
          <p>
            <AmountText usd={model.cost}>
              {(amount) => messages.workspace.regenerateBody(amount)}
            </AmountText>
          </p>
        </ConfirmDialog>
      )}
    </>
  );
}

/** The card's actions, except that a paid regenerate of a finished clip asks first. */
function ClipActionsWithConfirm({
  card,
  model,
  onRegenerate,
}: {
  card: SceneClipCardProps;
  model: ClipCardModel;
  onRegenerate: () => void;
}) {
  const isPaidAgain = model.hasClip && model.status !== "failed" && !model.isCamera;
  return (
    <ClipActions
      card={isPaidAgain ? { ...card, onGenerate: onRegenerate } : card}
      model={model}
      withUpload={false}
    />
  );
}

/** What the card shows in passing, gathered: why a clip cannot be made, staleness, words of
 * speech in an AI clip's prompt, test clips, and how the preview relates to the render. */
function sceneNotes(
  card: SceneClipCardProps,
  model: ClipCardModel,
  previewMode: PreviewMode,
  messages: Messages,
): WorkspaceNote[] {
  const notes: WorkspaceNote[] = [];
  const { blocker, status, clip, spokenWords } = model;
  if (blocker !== null && blocker !== "generating" && !card.isLocked) {
    notes.push({ text: messages.clip.blocker[blocker], isWarning: true });
  }
  if (status === "draft" && clip?.file_url) {
    notes.push({ text: messages.clip.staleHint, isWarning: true });
  }
  if (spokenWords.length > 0) {
    notes.push({
      text: messages.clip.speechInPrompt(spokenWords.join(", ")),
      isWarning: true,
    });
  }
  if (clip?.provider === "placeholder" && clip.file_url && status !== "generating") {
    notes.push({ text: messages.clip.testClip, isWarning: false });
  }
  if (clip?.file_url && status !== "generating") {
    notes.push({ text: previewNote(card, model, previewMode, messages), isWarning: false });
  }
  return notes;
}
