"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { ApprovePendingButton } from "@/components/approve-pending-button";
import { CharacterChips } from "@/components/character-chips";
import { EpisodeStoryboardEditor, charactersOf } from "@/components/episode-storyboard-stage";
import { ImageGeneratePanel } from "@/components/image-generate-panel";
import { ImageLightbox, type LightboxImage } from "@/components/image-lightbox";
import { ImageVersionHistory } from "@/components/image-version-history";
import { ProjectKitTextSetting } from "@/components/kit-text-field";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import {
  ASPECT_LAYOUTS,
  SceneImageCard,
  toAspectRatio,
  type SceneImageCardProps,
} from "@/components/scene-image-card";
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
import {
  RowMeta,
  StageWorkspace,
  WORKSPACE_MEDIA_QUERY,
  WorkspaceContinueButton,
  assetTone,
} from "@/components/stage-workspace";
import { useReportUnsavedChanges } from "@/components/unsaved-changes";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Card } from "@/components/ui/card";
import { useToast } from "@/components/ui/toast";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePendingIds } from "@/hooks/use-pending-ids";
import {
  latestProjectAfterApprovals,
  useAdvanceProject,
  useProject,
  useSaveScene,
} from "@/hooks/use-project";
import { useSceneDrafts } from "@/hooks/use-scene-drafts";
import {
  useApproveImage,
  useEditImage,
  useUploadSceneImage,
  useGenerateImages,
  useRegenerateImage,
} from "@/hooks/use-storyboard";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type {
  InvalidationRead,
  ProjectRead,
  RegenerateReasonBody,
  SceneChangeRead,
  SceneRead,
} from "@/lib/api-client";
import { canSkipReference, hasTwoCandidates, referenceFlowState } from "@/lib/storyboard";
import { routes } from "@/lib/routes";

function isImageApproved(scene: SceneRead) {
  return scene.current_image?.status === "approved";
}

export function StoryboardStage({ projectId }: { projectId: string }) {
  const { data: project, isPending, error: loadError, refetch } = useProject(projectId);

  if (isPending) {
    return <ImageSkeletons />;
  }
  if (loadError) {
    return <StageLoadError error={loadError} onRetry={() => void refetch()} />;
  }
  return project.format === "cartoon" ? (
    <EpisodeStoryboardEditor project={project} />
  ) : (
    <StoryboardEditor project={project} />
  );
}

function StoryboardEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const projectId = project.id;
  const scenes = project.scenes;
  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const queryClient = useQueryClient();
  const router = useRouter();

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const [pageError, setPageError] = useState<unknown>(null);
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  const [lightboxSceneId, setLightboxSceneId] = useState<string | null>(null);
  const [isContinuing, setIsContinuing] = useState(false);

  const { activeJobs, isPolling } = useJobPolling(projectId);
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const generateImages = useGenerateImages(projectId);
  const [autoContinue, setAutoContinue] = useStoredFlag("storyboard.autoContinue", false);
  const regenerateImage = useRegenerateImage(projectId);
  const editImage = useEditImage(projectId);
  const uploadImage = useUploadSceneImage(projectId);
  const approveImage = useApproveImage(projectId);
  const advance = useAdvanceProject(projectId);
  const saveScene = useSaveScene(projectId);
  const approvingIds = usePendingIds();
  const regeneratingIds = usePendingIds();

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

  const isStageReached = project.stage !== "script";
  const hasAnyImage = scenes.some((scene) => scene.current_image !== null);
  const approvedCount = scenes.filter(isImageApproved).length;
  const flowState = referenceFlowState(scenes);

  function setSceneError(sceneId: string, error: unknown) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: error }));
  }

  function handleGenerate({ skipReference }: { skipReference: boolean }) {
    setPageError(null);
    generateImages.mutate(skipReference, { onError: (error) => setPageError(error) });
  }

  function handleRegenerate(sceneId: string, reason?: RegenerateReasonBody) {
    setSceneError(sceneId, null);
    regeneratingIds
      .run(sceneId, () => regenerateImage.mutateAsync({ sceneId, reason }))
      .catch((error: unknown) => setSceneError(sceneId, error));
  }

  function handleApprove(sceneId: string) {
    setSceneError(sceneId, null);
    // Approving scene 1 queues nothing by itself; with the viewer's opt-in, the client then
    // asks for the remaining scenes (the same explicit request as the panel's button).
    const startsTheRest =
      autoContinue && sceneId === scenes[0]?.id && flowState.kind === "reference_pending";
    approvingIds
      .run(sceneId, () => approveImage.mutateAsync(sceneId))
      .then(() => {
        if (startsTheRest) {
          handleGenerate({ skipReference: false });
        }
      })
      .catch((error: unknown) => setSceneError(sceneId, error));
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("storyboard-stage-notice");
    try {
      await drafts.flushAll();
      // A saved prompt edit invalidates its image; check the latest data, not this render's.
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest || latest.scenes.length === 0 || !latest.scenes.every(isImageApproved)) {
        showToast({
          id: "storyboard-stage-notice",
          tone: "info",
          message: messages.storyboard.continueNeedsReview,
          duration: 0,
        });
        return;
      }
      await advance.mutateAsync();
      router.push(routes.project(projectId).voiceover);
    } catch (error) {
      setPageError(error);
    } finally {
      setIsContinuing(false);
    }
  }

  const handleRestored = useCallback(
    (result: SceneChangeRead) => addInvalidations(result.invalidations),
    [addInvalidations],
  );

  const lightboxImage = lightboxImageFor(scenes, lightboxSceneId, messages);

  /** M34: the library characters a scene shows and the references they send, or nothing. */
  function sceneCharacters(scene: SceneRead, index: number) {
    const shown = charactersOf(scene, project.library_cast);
    if (shown.length === 0) {
      return undefined;
    }
    return (
      <div className="flex flex-col gap-2">
        <CharacterChips characters={shown} showReferenceCounts />
        <p className="text-2xs text-muted">
          {messages.narrationCast.storyboardNote}
          {index > 0 && <> {messages.narrationCast.storyboardFirstScene}</>}
        </p>
      </div>
    );
  }

  function cardProps(scene: SceneRead, index: number): SceneImageCardProps {
    const characters = sceneCharacters(scene, index);
    return {
      // The narration preview stays above the characters in the card layout.
      summary: characters && (
        <div className="flex flex-col gap-2">
          <p className="line-clamp-3 text-sm text-muted-strong">
            <span className="sr-only">{messages.image.narrationPreview}: </span>
            {scene.narration}
          </p>
          {characters}
        </div>
      ),
      scene,
      sceneNumber: index + 1,
      aspectRatio,
      onInvalidations: addInvalidations,
      isReference: index === 0 && scenes.length > 1,
      imagePrompt: drafts.getValue(scene, "image_prompt"),
      isDirty: drafts.isDirty(scene.id),
      isSaving: drafts.isSaving(scene.id),
      isApproving: approvingIds.has(scene.id),
      isRegenerating: regeneratingIds.has(scene.id),
      isLocked: !isStageReached,
      error: drafts.getSaveError(scene.id) ?? sceneErrors[scene.id] ?? null,
      versionHistory: (
        <ImageVersionHistory
          projectId={projectId}
          scene={scene}
          sceneNumber={index + 1}
          aspectRatio={aspectRatio}
          isDisabled={
            !isStageReached ||
            scene.script_status !== "approved" ||
            scene.current_image?.status === "generating"
          }
          isInitiallyOpen={isWide && isStageReached}
          onRestored={handleRestored}
        />
      ),
      onPromptChange: (value) => drafts.setField(scene, "image_prompt", value),
      onSavePrompt: () => void drafts.save(scene.id).catch(() => undefined),
      onDiscardPrompt: () => drafts.discard(scene.id),
      onApprove: () => handleApprove(scene.id),
      onRegenerate: (reason) => handleRegenerate(scene.id, reason),
      onUpload: (file, hasLikenessConsent) =>
        uploadImage
          .mutateAsync({ sceneId: scene.id, file, hasLikenessConsent })
          .catch((error: unknown) => {
            setSceneError(scene.id, error);
            throw error;
          }),
      onEdit: (instruction) =>
        editImage.mutateAsync({ sceneId: scene.id, instruction }).catch((error: unknown) => {
          setSceneError(scene.id, error);
          throw error;
        }),
      onEnlarge: () => setLightboxSceneId(scene.id),
    };
  }

  const generateLabel =
    flowState.kind === "needs_reference"
      ? messages.storyboard.generate.needsReferenceButton
      : flowState.kind === "ready_for_rest"
        ? messages.storyboard.generate.readyButton(flowState.remainingCount)
        : null;
  usePageCommands(
    isStageReached && generateLabel && !drafts.hasUnsavedChanges && !generateImages.isPending
      ? [
          {
            id: "generate-images",
            group: "actions",
            label: generateLabel,
            icon: "image",
            run: () => handleGenerate({ skipReference: false }),
          },
        ]
      : [],
  );

  const approvePending = (
    <ApprovePendingButton project={project} kind="images" isDisabled={drafts.hasUnsavedChanges} />
  );
  const notices = (
    <>
      {!isStageReached && scenes.length > 0 && (
        <Alert tone="warning">
          <p>
            {hasAnyImage ? messages.storyboard.movedBackToScript : messages.storyboard.notReached}
          </p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {isStageReached && project.stage !== "storyboard" && (
        <PastStageNotice
          projectId={project.id}
          text={messages.storyboard.pastStage(messages.stage[project.stage])}
        />
      )}
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
    </>
  );
  function generatePanel(isCompact: boolean) {
    return (
      isStageReached && (
        <ImageGeneratePanel
          state={flowState}
          canSkipReference={canSkipReference(scenes)}
          isStarting={generateImages.isPending}
          isDisabled={drafts.hasUnsavedChanges}
          onGenerate={handleGenerate}
          autoContinue={autoContinue}
          onAutoContinueChange={setAutoContinue}
          isCompact={isCompact}
          hasTwoCandidates={hasTwoCandidates(project)}
        />
      )
    );
  }
  const lightbox = <ImageLightbox image={lightboxImage} onClose={() => setLightboxSceneId(null)} />;

  if (isWide && isStageReached && scenes.length > 0) {
    const toolbar = (
      <>
        <p className="min-w-0 flex-1 truncate text-xs text-muted">{messages.storyboard.intro}</p>
        {project.stage === "storyboard" && (
          <WorkspaceContinueButton
            label={messages.storyboard.continue}
            busyLabel={messages.storyboard.continuing}
            isAllApproved={approvedCount === scenes.length}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
          />
        )}
      </>
    );
    return (
      <>
        <StageWorkspace
          project={project}
          tones={scenes.map((scene) => assetTone(scene.current_image))}
          noneLabel={messages.workspace.noImage}
          row={(scene, _index, durationMs) => ({
            text: scene.narration,
            meta: <RowMeta durationMs={durationMs} version={scene.current_image?.version} />,
          })}
          sceneActions={
            <>
              {generatePanel(true)}
              {approvePending}
              <ProjectKitTextSetting project={project} />
            </>
          }
          actionsLabel={messages.workspace.actions.storyboard}
          activeJobCount={activeJobs.length}
          statusExtra={<ToFinish projectId={project.id} stage="storyboard" />}
          keysHint={messages.workspace.keysHints.storyboard}
          renderScene={(args) => (
            <SceneImageCard
              key={args.scene.id}
              {...cardProps(args.scene, args.index)}
              summary={sceneCharacters(args.scene, args.index)}
              workspace={{
                args,
                toolbar,
                notices,
                caption: (
                  <p className="whitespace-pre-line">
                    <span className="sr-only">{messages.image.narrationPreview}: </span>
                    {args.scene.narration}
                  </p>
                ),
              }}
            />
          )}
        />
        {lightbox}
      </>
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6 pb-28">
        <StageHeader
          title={messages.storyboard.heading}
          intro={messages.storyboard.intro}
          actions={approvePending}
        />

        {notices}
        {generatePanel(false)}
        {scenes.length > 0 && <ProjectKitTextSetting project={project} />}

        {scenes.length === 0 ? (
          <StageEmptyState
            title={messages.storyboard.noScenesTitle}
            body={messages.storyboard.noScenesBody}
            action={<StageLink projectId={projectId} stage="script" />}
          />
        ) : (
          <ol className={`grid gap-4 ${ASPECT_LAYOUTS[aspectRatio].gridClassName}`}>
            {scenes.map((scene, index) => (
              <li key={scene.id} className="flex">
                <SceneImageCard {...cardProps(scene, index)} />
              </li>
            ))}
          </ol>
        )}

        {scenes.length > 0 && project.stage === "storyboard" && (
          <ContinueBar
            approvedCount={approvedCount}
            totalCount={scenes.length}
            label={messages.storyboard.continue}
            busyLabel={messages.storyboard.continuing}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
            extra={<ToFinish projectId={project.id} stage="storyboard" />}
          />
        )}

        {lightbox}
      </div>
    </CardPage>
  );
}

function lightboxImageFor(
  scenes: SceneRead[],
  sceneId: string | null,
  messages: Messages,
): LightboxImage | null {
  const index = scenes.findIndex((scene) => scene.id === sceneId);
  const image = index === -1 ? null : scenes[index].current_image;
  if (!image?.file_url) {
    return null;
  }
  return {
    fileUrl: image.file_url,
    alt: messages.image.alt(index + 1, image.version),
    title: messages.lightbox.title(index + 1),
  };
}

function ImageSkeletons() {
  return (
    <div aria-hidden="true" className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      {[0, 1, 2, 3].map((index) => (
        <Card key={index} className="flex animate-pulse flex-col gap-3 p-4">
          <div className="h-4 w-24 rounded-control bg-surface-subtle" />
          <div className="aspect-video rounded-control bg-surface-subtle" />
          <div className="h-10 rounded-control bg-surface-subtle" />
        </Card>
      ))}
    </div>
  );
}
