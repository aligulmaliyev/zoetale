"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { AmountText, Price, useCreditText } from "@/components/credits";
import { ApprovePendingButton } from "@/components/approve-pending-button";
import { ClipVersionHistory } from "@/components/clip-version-history";
import { ProjectAutoClips, ProjectQualitySettings } from "@/components/project-quality-settings";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { ASPECT_LAYOUTS, toAspectRatio } from "@/components/scene-image-card";
import { SceneClipCard, type SceneClipCardProps } from "@/components/scene-clip-card";
import { AnimationWorkspace } from "@/components/animation-workspace";
import { WORKSPACE_MEDIA_QUERY } from "@/components/stage-workspace";
import {
  ContinueBar,
  ToFinish,
  StageEmptyState,
  StageHeader,
  StageLink,
  StageLoadError,
  PastStageNotice,
} from "@/components/stage-layout";
import { CardPage } from "@/components/stage-card-page";
import { useReportUnsavedChanges } from "@/components/unsaved-changes";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Icon } from "@/components/ui/icon";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useToast } from "@/components/ui/toast";
import {
  useApproveClip,
  useClipEstimate,
  useGenerateClips,
  useGenerateMotionPrompts,
  useRegenerateClip,
  useRestoreAmbience,
  useContinueClip,
  useGenerateClipSound,
  useDetectRegions,
  useSaveRegions,
  useSetAmbientMode,
  useSetClipSource,
  useUploadSceneClip,
  useAudioMix,
  useVideoPricing,
} from "@/hooks/use-animation";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePendingIds } from "@/hooks/use-pending-ids";
import {
  latestProjectAfterApprovals,
  useAdvanceProject,
  useProject,
  useSaveScene,
  useSplitScene,
} from "@/hooks/use-project";
import { useSceneDrafts } from "@/hooks/use-scene-drafts";
import { useMessages } from "@/i18n/locale-provider";
import type {
  CharacterRegionEdit,
  ClipSource,
  AmbientMode,
  ClipEstimateRead,
  InvalidationRead,
  JobRead,
  ProjectRead,
  SceneClipChangeRead,
  RegenerateReasonBody,
  SceneRead,
} from "@/lib/api-client";
import { ambienceMix, sceneAmbience, sceneAudioSegments } from "@/lib/clip-preview";
import { isStageBefore } from "@/lib/stage-gates";
import { canGenerateAllClips, engineBlocker, sceneEstimate, sceneSpeech } from "@/lib/video";
import { routes } from "@/lib/routes";

function isClipApproved(scene: SceneRead) {
  return scene.current_clip?.status === "approved";
}

export function AnimationStage({ projectId }: { projectId: string }) {
  const { data: project, isPending, error, refetch } = useProject(projectId);
  if (isPending) {
    return <ClipSkeletons />;
  }
  if (error) {
    return <StageLoadError error={error} onRetry={() => void refetch()} />;
  }
  return <AnimationEditor project={project} />;
}

function AnimationEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const creditText = useCreditText();
  const projectId = project.id;
  const scenes = project.scenes;
  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const queryClient = useQueryClient();
  const router = useRouter();

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const [pageError, setPageError] = useState<unknown>(null);
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  const [isContinuing, setIsContinuing] = useState(false);
  const [isConfirmingRewrite, setIsConfirmingRewrite] = useState(false);
  const [rewriteSceneId, setRewriteSceneId] = useState<string | null>(null);
  const [isConfirmingRegenerateAll, setIsConfirmingRegenerateAll] = useState(false);
  // "Generate the missing clips" from the palette asks with the price first (the button
  // shows the price on itself).
  const [isConfirmingGenerateMissing, setIsConfirmingGenerateMissing] = useState(false);

  const isFrozen = project.stage === "completed";
  const isStageReached = !isStageBefore(project.stage, "animation");
  const isLocked = !isStageReached || isFrozen;
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);

  const { activeJobs, isPolling } = useJobPolling(projectId);
  const allEstimate = useClipEstimate(projectId, "all", isStageReached);
  const missingEstimate = useClipEstimate(projectId, "missing", isStageReached);
  const pricing = useVideoPricing();
  const writePrompts = useGenerateMotionPrompts(projectId);
  const generateClips = useGenerateClips(projectId);
  const regenerateClip = useRegenerateClip(projectId);
  const approveClip = useApproveClip(projectId);
  const advance = useAdvanceProject(projectId);
  const saveScene = useSaveScene(projectId);
  const approvingIds = usePendingIds();
  const generatingIds = usePendingIds();
  const ambienceSavingIds = usePendingIds();
  const restoringIds = usePendingIds();
  const audioMix = useAudioMix();
  const setAmbientMode = useSetAmbientMode(projectId);
  const setClipSource = useSetClipSource(projectId);
  const uploadClip = useUploadSceneClip(projectId);
  const clipSourceSavingIds = usePendingIds();
  const promptSceneIds = usePendingIds();
  const restoreAmbience = useRestoreAmbience(projectId);
  const continueClip = useContinueClip(projectId);
  const continuingIds = usePendingIds();
  const generateSound = useGenerateClipSound(projectId);
  const soundIds = usePendingIds();
  const detectRegions = useDetectRegions(projectId);
  const saveRegions = useSaveRegions(projectId);
  const detectingIds = usePendingIds();
  const regionSavingIds = usePendingIds();
  const splitScene = useSplitScene(projectId);
  const splittingIds = usePendingIds();
  const mix = audioMix.data ? ambienceMix(audioMix.data) : null;

  const addInvalidations = useCallback((added: InvalidationRead[]) => {
    setInvalidations((current) => mergeInvalidations(current, added));
  }, []);

  const drafts = useSceneDrafts({
    scenes,
    saveScene: async (sceneId, changes) => {
      const result = await saveScene(sceneId, changes);
      addInvalidations(result.invalidations);
    },
  });
  useReportUnsavedChanges(drafts.hasUnsavedChanges);

  const approvedCount = scenes.filter(isClipApproved).length;
  const withApprovedImage = scenes.filter((scene) => scene.current_image?.status === "approved");
  const hasEmptyPrompt = withApprovedImage.some((scene) => !scene.motion_prompt.trim());
  const hasAnyClip = scenes.some((scene) => scene.current_clip !== null);
  // The request returns at once; the prompts are written by a job the page polls.
  const promptJobs = activeJobs.filter((job) => job.job_type === "generate_motion_prompts");
  const isWritingPrompts = writePrompts.isPending || promptJobs.length > 0;
  const writingSceneIds = new Set(promptJobs.flatMap((job) => jobSceneIds(job)));
  // A detection's target is the image version it reads; the image check (M32) finds the
  // boxes too.
  const detectingImageIds = new Set(
    activeJobs
      .filter(
        (job) =>
          job.job_type === "detect_character_regions" || job.job_type === "review_scene_image",
      )
      .map((job) => job.target_id),
  );
  // A new prompt sends a finished clip back to draft: a new clip is paid again.
  const hasFinishedClip = (scene: SceneRead) =>
    scene.current_clip?.status === "approved" || scene.current_clip?.status === "pending_approval";
  const rewriteScene = scenes.find((scene) => scene.id === rewriteSceneId) ?? null;
  const [fixSceneId, setFixSceneId] = useState<string | null>(null);
  const fixScene = scenes.find((scene) => scene.id === fixSceneId) ?? null;

  function setSceneError(sceneId: string, value: unknown) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: value }));
  }

  function handleWritePrompts(includeExisting: boolean) {
    setPageError(null);
    writePrompts.mutate(
      { includeExisting },
      {
        onError: (value) => setPageError(value),
        onSettled: () => setIsConfirmingRewrite(false),
      },
    );
  }

  function rewriteScenePrompt(sceneId: string) {
    setSceneError(sceneId, null);
    setRewriteSceneId(null);
    promptSceneIds
      .run(sceneId, () => writePrompts.mutateAsync({ includeExisting: true, sceneIds: [sceneId] }))
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  /** M33: the prompt written again to avoid what the clip check found (asked first). */
  function fixScenePrompt(sceneId: string) {
    setSceneError(sceneId, null);
    setFixSceneId(null);
    promptSceneIds
      .run(sceneId, () =>
        writePrompts.mutateAsync({ includeExisting: true, sceneIds: [sceneId], fixIssues: true }),
      )
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  function handleRewriteScenePrompt(scene: SceneRead) {
    if (hasFinishedClip(scene)) {
      setRewriteSceneId(scene.id);
      return;
    }
    rewriteScenePrompt(scene.id);
  }

  function handleGenerateAll(estimate: ClipEstimateRead, includeExisting: boolean) {
    setPageError(null);
    generateClips.mutate(
      { includeExisting, expectedCostUsd: estimate.total_usd },
      {
        onError: (value) => setPageError(value),
        onSettled: () => setIsConfirmingRegenerateAll(false),
      },
    );
  }

  function handleGenerate(scene: SceneRead, reason?: RegenerateReasonBody) {
    const estimate = sceneEstimate(allEstimate.data, scene.id);
    if (!estimate) {
      return;
    }
    setSceneError(scene.id, null);
    generatingIds
      .run(scene.id, () =>
        regenerateClip.mutateAsync({
          sceneId: scene.id,
          expectedCostUsd: estimate.cost_usd,
          reason,
        }),
      )
      .catch((value: unknown) => setSceneError(scene.id, value));
  }

  function handleAmbientMode(sceneId: string, mode: AmbientMode | null) {
    setSceneError(sceneId, null);
    ambienceSavingIds
      .run(sceneId, () => setAmbientMode.mutateAsync({ sceneId, mode }))
      .then((result) => addInvalidations(result.invalidations))
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  function handleClipSource(sceneId: string, source: ClipSource) {
    setSceneError(sceneId, null);
    clipSourceSavingIds
      .run(sceneId, () => setClipSource.mutateAsync({ sceneId, source }))
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  function handleDetectRegions(sceneId: string) {
    setSceneError(sceneId, null);
    detectingIds
      .run(sceneId, () => detectRegions.mutateAsync(sceneId))
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  /** Rejects on failure (the panel keeps its draft); the card shows the error. */
  async function handleSaveRegions(sceneId: string, regions: CharacterRegionEdit[]) {
    setSceneError(sceneId, null);
    try {
      const result = await regionSavingIds.run(sceneId, () =>
        saveRegions.mutateAsync({ sceneId, regions }),
      );
      addInvalidations(result.invalidations);
    } catch (value: unknown) {
      setSceneError(sceneId, value);
      throw value;
    }
  }

  function handleRestoreAmbience(scene: SceneRead) {
    const clip = scene.current_clip;
    if (!clip) {
      return;
    }
    setSceneError(scene.id, null);
    restoringIds
      .run(scene.id, () => restoreAmbience.mutateAsync({ sceneId: scene.id, clipId: clip.id }))
      .catch((value: unknown) => setSceneError(scene.id, value));
  }

  function handleContinueClip(scene: SceneRead, expectedCostUsd: number) {
    const clip = scene.current_clip;
    if (!clip) {
      return;
    }
    setSceneError(scene.id, null);
    continuingIds
      .run(scene.id, () =>
        continueClip.mutateAsync({ sceneId: scene.id, clipId: clip.id, expectedCostUsd }),
      )
      .catch((value: unknown) => setSceneError(scene.id, value));
  }

  function handleSplit(scene: SceneRead, at: number) {
    setSceneError(scene.id, null);
    splittingIds
      .run(scene.id, () => splitScene.mutateAsync({ sceneId: scene.id, at }))
      .then((result) => {
        addInvalidations(result.invalidations);
        showToast({ tone: "success", message: messages.clip.split.done, duration: 4000 });
      })
      .catch((value: unknown) => setSceneError(scene.id, value));
  }

  function handleGenerateSound(scene: SceneRead, expectedCostUsd: number) {
    const clip = scene.current_clip;
    if (!clip) {
      return;
    }
    setSceneError(scene.id, null);
    soundIds
      .run(scene.id, () =>
        generateSound.mutateAsync({ sceneId: scene.id, clipId: clip.id, expectedCostUsd }),
      )
      .catch((value: unknown) => setSceneError(scene.id, value));
  }

  function handleApprove(sceneId: string) {
    setSceneError(sceneId, null);
    approvingIds
      .run(sceneId, () => approveClip.mutateAsync(sceneId))
      .catch((value: unknown) => setSceneError(sceneId, value));
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("animation-stage-notice");
    try {
      await drafts.flushAll();
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest || latest.scenes.length === 0 || !latest.scenes.every(isClipApproved)) {
        showToast({
          id: "animation-stage-notice",
          tone: "info",
          message: messages.animation.continueNeedsReview,
          duration: 0,
        });
        return;
      }
      await advance.mutateAsync();
      router.push(routes.project(projectId).render);
    } catch (value) {
      setPageError(value);
    } finally {
      setIsContinuing(false);
    }
  }

  const handleRestored = useCallback(
    (result: SceneClipChangeRead) => addInvalidations(result.invalidations),
    [addInvalidations],
  );

  const engine = pricing.data?.ai ?? null;
  const blocker = engineBlocker(pricing.data);
  const isComputeBilled = engine?.basis === "compute";
  // Lip-sync clips are always billed by GPU time.
  const hasComputeBilledClips =
    isComputeBilled || scenes.some((scene) => scene.clip_source === "lip_sync");
  const text = messages.animation;

  function cardProps(scene: SceneRead, index: number, isWorkspace = false): SceneClipCardProps {
    return {
      scene,
      sceneNumber: index + 1,
      aspectRatio,
      estimate: sceneEstimate(allEstimate.data, scene.id),
      speech: sceneSpeech(project, scene, messages.clip.narrator),
      audioSegments: sceneAudioSegments(project, scene),
      ambience: sceneAmbience(project, scene, mix),
      defaultAmbientMode: project.ambient_mode,
      mouthMotion: project.mouth_motion,
      isEpisode: project.format === "cartoon",
      isSavingAmbience: ambienceSavingIds.has(scene.id),
      isRestoringAmbience: restoringIds.has(scene.id),
      onAmbientModeChange: (mode) => handleAmbientMode(scene.id, mode),
      onRestoreAmbience: () => handleRestoreAmbience(scene),
      onContinue: (cost) => handleContinueClip(scene, cost),
      isContinuing: continuingIds.has(scene.id),
      soundEngine: pricing.data?.ambience ?? null,
      onGenerateSound: (cost) => handleGenerateSound(scene, cost),
      isGeneratingSound: soundIds.has(scene.id),
      onSplit: (at) => handleSplit(scene, at),
      isSplitting: splittingIds.has(scene.id),
      onUpload: (file) =>
        uploadClip.mutateAsync({ sceneId: scene.id, file }).catch((error: unknown) => {
          setSceneError(scene.id, error);
          throw error;
        }),
      cast: project.cast,
      isDetectingRegions:
        detectingIds.has(scene.id) ||
        (scene.current_image !== null && detectingImageIds.has(scene.current_image.id)),
      isSavingRegions: regionSavingIds.has(scene.id),
      onDetectRegions: () => handleDetectRegions(scene.id),
      onSaveRegions: (regions) => handleSaveRegions(scene.id, regions),
      isSavingClipSource: clipSourceSavingIds.has(scene.id),
      onClipSourceChange: (source) => handleClipSource(scene.id, source),
      motionPrompt: drafts.getValue(scene, "motion_prompt"),
      isDirty: drafts.isDirty(scene.id),
      isSaving: drafts.isSaving(scene.id),
      isApproving: approvingIds.has(scene.id),
      isGenerating: generatingIds.has(scene.id),
      isLocked,
      error: drafts.getSaveError(scene.id) ?? sceneErrors[scene.id] ?? null,
      versionHistory: (
        <ClipVersionHistory
          projectId={projectId}
          scene={scene}
          aspectRatio={aspectRatio}
          isDisabled={isLocked || scene.current_clip?.status === "generating"}
          onRestored={handleRestored}
          isInitiallyOpen={isWorkspace}
        />
      ),
      isWritingPrompt: promptSceneIds.has(scene.id) || writingSceneIds.has(scene.id),
      canRewritePrompt: !drafts.hasUnsavedChanges && !isWritingPrompts,
      onRewritePrompt: () => handleRewriteScenePrompt(scene),
      onFixPrompt: () => setFixSceneId(scene.id),
      onPromptChange: (value) => drafts.setField(scene, "motion_prompt", value),
      onSavePrompt: () => void drafts.save(scene.id).catch(() => undefined),
      onDiscardPrompt: () => drafts.discard(scene.id),
      onApprove: () => handleApprove(scene.id),
      onGenerate: (reason) => handleGenerate(scene, reason),
    };
  }

  const stageActions = isLocked ? null : (
    <>
      <ApprovePendingButton project={project} kind="clips" isDisabled={drafts.hasUnsavedChanges} />
      {(hasEmptyPrompt || isWritingPrompts) && (
        <Button
          onClick={() => handleWritePrompts(false)}
          isLoading={isWritingPrompts}
          disabled={drafts.hasUnsavedChanges || isPolling}
          title={text.promptsHint}
        >
          {isWritingPrompts ? text.writingPrompts : text.writePrompts}
        </Button>
      )}
      {withApprovedImage.length > 0 && (
        <Button
          variant="ghost"
          onClick={() => setIsConfirmingRewrite(true)}
          disabled={drafts.hasUnsavedChanges || isPolling || isWritingPrompts}
        >
          {text.rewritePrompts}
        </Button>
      )}
    </>
  );

  const stageNotices = (
    <>
      {!isStageReached && (
        <Alert tone="warning">
          <p>{text.notReached}</p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {isStageReached && project.stage !== "animation" && !isFrozen && (
        <PastStageNotice
          projectId={project.id}
          text={text.pastStage(messages.stage[project.stage])}
        />
      )}
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
      {isWritingPrompts && <Alert tone="info">{text.writingPromptsHint}</Alert>}
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
    </>
  );

  const settingsText = (
    <>
      {text.settings(
        engine === null
          ? messages.videoSettings.priceLoading
          : engine.provider === "placeholder"
            ? messages.videoSettings.engines.placeholder
            : messages.videoSettings.engines.runpod_wan,
        messages.videoSettings.resolutions[project.video_resolution],
        engine === null
          ? messages.videoSettings.priceLoading
          : blocker !== null
            ? messages.videoSettings.engineBlocked[blocker]
            : isComputeBilled
              ? messages.videoSettings.computePrice(creditText(engine.price_per_second_usd * 60))
              : messages.clipSource.free,
      )}
      {" · "}
      {text.mouthMotion(messages.videoSettings.mouthMotions[project.mouth_motion])}
    </>
  );

  const missingClips = missingEstimate.data;
  const allClips = allEstimate.data;
  const isClipActionFree = !isLocked && !generateClips.isPending && !drafts.hasUnsavedChanges;
  usePageCommands([
    ...(isClipActionFree &&
    missingClips &&
    missingClips.scenes.length > 0 &&
    canGenerateAllClips(scenes, missingClips)
      ? [
          {
            id: "generate-clips",
            group: "actions" as const,
            label: messages.commands.generateMissingClips,
            icon: "clapper" as const,
            detail: { kind: "price" as const, text: `≈ ${creditText(missingClips.total_usd)}` },
            run: () => setIsConfirmingGenerateMissing(true),
          },
        ]
      : []),
    ...(isClipActionFree && allClips && hasAnyClip
      ? [
          {
            id: "regenerate-clips",
            group: "actions" as const,
            label: messages.commands.regenerateAllClips,
            icon: "refresh" as const,
            detail: { kind: "price" as const, text: `≈ ${creditText(allClips.total_usd)}` },
            run: () => setIsConfirmingRegenerateAll(true),
          },
        ]
      : []),
  ]);

  const costPanel = (
    <CostPanel
      scenes={scenes}
      missing={missingEstimate.data}
      all={allEstimate.data}
      isLoading={missingEstimate.isPending || allEstimate.isPending}
      isError={missingEstimate.isError || allEstimate.isError}
      isLocked={isLocked}
      isStarting={generateClips.isPending}
      isBusy={generateClips.isPending || drafts.hasUnsavedChanges}
      isWritingPrompts={isWritingPrompts}
      hasAnyClip={hasAnyClip}
      isComputeBilled={hasComputeBilledClips}
      isSoundNonCommercial={pricing.data?.ambience?.is_commercial_use_allowed === false}
      onRetry={() => {
        void missingEstimate.refetch();
        void allEstimate.refetch();
      }}
      onGenerateAll={(estimate) => handleGenerateAll(estimate, false)}
      onRegenerateAll={() => setIsConfirmingRegenerateAll(true)}
    />
  );

  const dialogs = (
    <>
      <ConfirmDialog
        isOpen={isConfirmingRewrite}
        title={text.rewritePrompts}
        confirmLabel={text.rewritePrompts}
        isConfirming={writePrompts.isPending}
        onConfirm={() => handleWritePrompts(true)}
        onCancel={() => setIsConfirmingRewrite(false)}
      >
        <p>{text.promptsHint}</p>
        {scenes.some(hasFinishedClip) && <p className="mt-2">{text.rewriteAllClipsWarning}</p>}
      </ConfirmDialog>
      <ConfirmDialog
        isOpen={rewriteScene !== null}
        title={messages.clip.rewritePromptTitle}
        confirmLabel={messages.clip.rewritePrompt}
        isConfirming={false}
        onConfirm={() => rewriteScene && rewriteScenePrompt(rewriteScene.id)}
        onCancel={() => setRewriteSceneId(null)}
      >
        <p>{messages.clip.rewritePromptClipWarning}</p>
      </ConfirmDialog>
      <ConfirmDialog
        isOpen={fixScene !== null}
        title={messages.clipReview.fixTitle}
        confirmLabel={messages.clipReview.fix}
        isConfirming={false}
        onConfirm={() => fixScene && fixScenePrompt(fixScene.id)}
        onCancel={() => setFixSceneId(null)}
      >
        <p>{messages.clipReview.fixBody}</p>
      </ConfirmDialog>
      {missingEstimate.data && (
        <ConfirmDialog
          isOpen={isConfirmingGenerateMissing}
          title={text.generateMissingTitle}
          confirmLabel={
            <AmountText usd={missingEstimate.data.total_usd} variant="mono">
              {(amount) => text.generateAll(amount)}
            </AmountText>
          }
          isConfirming={generateClips.isPending}
          onConfirm={() => {
            if (missingEstimate.data) {
              handleGenerateAll(missingEstimate.data, false);
            }
            setIsConfirmingGenerateMissing(false);
          }}
          onCancel={() => setIsConfirmingGenerateMissing(false)}
        >
          <p>
            <AmountText usd={missingEstimate.data.total_usd}>
              {(amount) => text.generateMissingBody(missingEstimate.data.scenes.length, amount)}
            </AmountText>
          </p>
        </ConfirmDialog>
      )}
      {allEstimate.data && (
        <ConfirmDialog
          isOpen={isConfirmingRegenerateAll}
          title={text.regenerateAllTitle}
          confirmLabel={text.regenerateAllConfirm}
          isConfirming={generateClips.isPending}
          onConfirm={() => allEstimate.data && handleGenerateAll(allEstimate.data, true)}
          onCancel={() => setIsConfirmingRegenerateAll(false)}
        >
          <p>
            <AmountText usd={allEstimate.data.total_usd}>
              {(amount) => text.regenerateAllBody(amount)}
            </AmountText>
          </p>
        </ConfirmDialog>
      )}
    </>
  );

  if (isWide && isStageReached && scenes.length > 0) {
    const isAllApproved = approvedCount === scenes.length;
    return (
      <>
        <AnimationWorkspace
          project={project}
          cardProps={(scene, index) => cardProps(scene, index, true)}
          estimate={allEstimate.data}
          activeJobCount={activeJobs.length}
          statusExtra={<ToFinish projectId={project.id} stage="animation" />}
          toolbar={
            <>
              <p className="min-w-0 flex-1 truncate text-xs text-muted-strong">
                <span className="text-muted">{text.settingsLabel}: </span>
                {settingsText}
              </p>
              {project.stage === "animation" && (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => void handleContinue()}
                  isLoading={isContinuing}
                  disabled={!isAllApproved || isPolling}
                  className="shrink-0"
                >
                  {isContinuing ? text.continuing : text.continue}
                  {!isContinuing && <Icon name="arrowRight" />}
                </Button>
              )}
            </>
          }
          notices={
            <>
              {stageNotices}
              {engine?.provider === "placeholder" && (
                <p className="truncate text-xs text-muted">{text.testMode}</p>
              )}
            </>
          }
          sceneActions={
            <>
              {costPanel}
              <ProjectQualitySettings project={project} />
              <ProjectAutoClips project={project} />
              {stageActions && <div className="flex flex-wrap gap-2">{stageActions}</div>}
            </>
          }
        />
        {dialogs}
      </>
    );
  }

  const cardLayout = (
    <div className="flex flex-col gap-6 pb-28">
      <StageHeader title={text.heading} intro={text.intro} actions={stageActions} />

      {stageNotices}

      {isStageReached && scenes.length > 0 && (
        <Card className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
            <p>
              <span className="text-muted">{text.settingsLabel}: </span>
              {settingsText}
            </p>
            <p className="text-xs text-muted">{text.settingsHint}</p>
          </div>
          {engine?.provider === "placeholder" && <Alert tone="info">{text.testMode}</Alert>}
          <ProjectQualitySettings project={project} />
          <ProjectAutoClips project={project} />
          {costPanel}
        </Card>
      )}

      {scenes.length === 0 ? (
        <StageEmptyState
          title={text.noScenesTitle}
          body={text.noScenesBody}
          action={<StageLink projectId={projectId} stage="script" />}
        />
      ) : (
        <ol className={`grid gap-4 ${ASPECT_LAYOUTS[aspectRatio].gridClassName}`}>
          {scenes.map((scene, index) => (
            <li key={scene.id} className="flex">
              <SceneClipCard {...cardProps(scene, index)} />
            </li>
          ))}
        </ol>
      )}

      {scenes.length > 0 && project.stage === "animation" && (
        <ContinueBar
          approvedCount={approvedCount}
          totalCount={scenes.length}
          label={text.continue}
          busyLabel={text.continuing}
          isContinuing={isContinuing}
          isDisabled={isPolling}
          onContinue={() => void handleContinue()}
          extra={<ToFinish projectId={project.id} stage="animation" />}
        />
      )}

      {dialogs}
    </div>
  );

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      {cardLayout}
    </CardPage>
  );
}

interface CostPanelProps {
  scenes: SceneRead[];
  missing: ClipEstimateRead | undefined;
  all: ClipEstimateRead | undefined;
  isLoading: boolean;
  isError: boolean;
  isLocked: boolean;
  /** "Generate all clips" was pressed and its request is in flight. */
  isStarting: boolean;
  /** Paid actions wait: a request is in flight or a motion prompt is not saved yet. */
  isBusy: boolean;
  /** Motion prompts are being written: scenes without one are waiting, not blocked. */
  isWritingPrompts: boolean;
  hasAnyClip: boolean;
  /** Some clips are billed by GPU time (estimated before, recorded after). */
  isComputeBilled: boolean;
  /** M31b: the clip sound engine's weights are licensed for non-commercial use only. */
  isSoundNonCommercial: boolean;
  onRetry: () => void;
  onGenerateAll: (estimate: ClipEstimateRead) => void;
  onRegenerateAll: () => void;
}

/** The estimate before anything paid starts, and the buttons that pay for it. */
function CostPanel({
  scenes,
  missing,
  all,
  isLoading,
  isError,
  isLocked,
  isStarting,
  isBusy,
  isWritingPrompts,
  hasAnyClip,
  isComputeBilled,
  isSoundNonCommercial,
  onRetry,
  onGenerateAll,
  onRegenerateAll,
}: CostPanelProps) {
  const messages = useMessages();
  const text = messages.animation;
  if (isError) {
    return (
      <Alert tone="error">
        <span className="flex flex-wrap items-center gap-2">
          {text.estimateError}
          <Button size="sm" onClick={onRetry}>
            {messages.common.retry}
          </Button>
        </span>
      </Alert>
    );
  }
  if (isLoading || !missing || !all) {
    return (
      <p role="status" className="text-sm text-muted">
        {text.estimateLoading}
      </p>
    );
  }
  const isFree = all.price_per_second_usd === 0;
  const canGenerate = canGenerateAllClips(scenes, missing);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm">
          <span className="text-muted">{text.totalLabel}: </span>
          <span className="font-semibold">
            {missing.scenes.length === 0 ? (
              text.nothingMissing
            ) : isFree ? (
              text.free
            ) : (
              <Price usd={missing.total_usd} />
            )}
          </span>
        </p>
        <div className="flex flex-wrap gap-2">
          {hasAnyClip && (
            <Button variant="ghost" onClick={onRegenerateAll} disabled={isLocked || isBusy}>
              <AmountText usd={all.total_usd}>{(amount) => text.regenerateAll(amount)}</AmountText>
            </Button>
          )}
          {missing.scenes.length > 0 && (
            <Button
              variant="primary"
              onClick={() => onGenerateAll(missing)}
              isLoading={isStarting}
              disabled={isLocked || isBusy || !canGenerate}
            >
              {isStarting ? (
                text.generatingAll
              ) : (
                <AmountText usd={missing.total_usd} variant="mono">
                  {(amount) => text.generateAll(amount)}
                </AmountText>
              )}
            </Button>
          )}
        </div>
      </div>
      {missing.scenes.length > 0 && !canGenerate && !isWritingPrompts && (
        <p className="text-xs text-muted-strong">{text.blockedHint}</p>
      )}
      {isComputeBilled && <p className="text-xs text-muted">{text.costNoteCompute}</p>}
      {missing.ambience_total_usd > 0 && (
        <p className="text-xs text-muted">
          <AmountText usd={missing.ambience_total_usd}>
            {(amount) => text.soundAfterClips(amount)}
          </AmountText>
        </p>
      )}
      {isSoundNonCommercial && (
        <p className="text-xs font-medium text-accent-strong">{messages.clipSound.nonCommercial}</p>
      )}
    </div>
  );
}

/** The scenes a motion prompt job writes (from its payload). */
function jobSceneIds(job: JobRead): string[] {
  const ids = (job.payload as { scene_ids?: unknown } | null)?.scene_ids;
  return Array.isArray(ids) ? ids.filter((id): id is string => typeof id === "string") : [];
}

function ClipSkeletons() {
  return (
    <div aria-hidden="true" className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      {[0, 1, 2, 3].map((index) => (
        <Card key={index} className="flex animate-pulse flex-col gap-3 p-4">
          <div className="h-4 w-24 rounded-control bg-surface-subtle" />
          <div className="aspect-video rounded-control bg-surface-subtle" />
          <div className="h-20 rounded-control bg-surface-subtle" />
        </Card>
      ))}
    </div>
  );
}
