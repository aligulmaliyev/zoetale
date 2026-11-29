"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { ApprovePendingButton } from "@/components/approve-pending-button";
import { CharacterChips } from "@/components/character-chips";
import { ImageLightbox, type LightboxImage } from "@/components/image-lightbox";
import { ImageVersionHistory } from "@/components/image-version-history";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import {
  ASPECT_LAYOUTS,
  SceneImageCard,
  toAspectRatio,
  type SceneImageCardProps,
} from "@/components/scene-image-card";
import { SceneLocation } from "@/components/scene-location";
import {
  ContinueBar,
  ToFinish,
  StageEmptyState,
  StageHeader,
  StageLink,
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
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useToast } from "@/components/ui/toast";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePendingIds } from "@/hooks/use-pending-ids";
import { latestProjectAfterApprovals, useAdvanceProject, useSaveScene } from "@/hooks/use-project";
import { useSceneDrafts } from "@/hooks/use-scene-drafts";
import { useSeries } from "@/hooks/use-series";
import {
  useApproveImage,
  useEditImage,
  useUploadSceneImage,
  useGenerateImages,
  useRegenerateImage,
} from "@/hooks/use-storyboard";
import { formatList } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type {
  CharacterRead,
  InvalidationRead,
  ProjectRead,
  SceneChangeRead,
  SceneRead,
} from "@/lib/api-client";
import { CHARACTER_REFERENCE_BUDGET } from "@/lib/characters";
import { speakerOf } from "@/lib/dialogue";
import { hasTwoCandidates } from "@/lib/storyboard";
import { routes } from "@/lib/routes";

function isImageApproved(scene: SceneRead) {
  return scene.current_image?.status === "approved";
}

function needsImage(scene: SceneRead) {
  const status = scene.current_image?.status;
  return status === undefined || status === "draft" || status === "failed";
}

/** The cast members a scene shows, in its order (an episode's cast, or M34 library characters). */
export function charactersOf<T extends { id: string }>(scene: SceneRead, cast: T[]): T[] {
  return scene.character_ids.flatMap((id) => cast.find((character) => character.id === id) ?? []);
}

/** The Storyboard page of an episode: one image per scene, made from the cast's designs. */
export function EpisodeStoryboardEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const projectId = project.id;
  const scenes = project.scenes;
  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const queryClient = useQueryClient();
  const router = useRouter();

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const [pageError, setPageError] = useState<unknown>(null);
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  const [lightbox, setLightbox] = useState<LightboxImage | null>(null);
  const [isContinuing, setIsContinuing] = useState(false);

  const { activeJobs, isPolling } = useJobPolling(projectId);
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const generateImages = useGenerateImages(projectId);
  const regenerateImage = useRegenerateImage(projectId);
  const editImage = useEditImage(projectId);
  const uploadImage = useUploadSceneImage(projectId);
  const approveImage = useApproveImage(projectId);
  const advance = useAdvanceProject(projectId);
  const saveScene = useSaveScene(projectId);
  const series = useSeries(project.series_id);
  const locations = series.data?.locations ?? [];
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

  const isFrozen = project.stage === "completed";
  const isStageReached = project.stage !== "script";
  const lacking = scenes.filter(needsImage);
  const approvedCount = scenes.filter(isImageApproved).length;
  const unready = project.cast.filter(
    (character) =>
      !character.is_ready && lacking.some((scene) => scene.character_ids.includes(character.id)),
  );

  function setSceneError(sceneId: string, error: unknown) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: error }));
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("episode-storyboard-stage-notice");
    try {
      await drafts.flushAll();
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest || latest.scenes.length === 0 || !latest.scenes.every(isImageApproved)) {
        showToast({
          id: "episode-storyboard-stage-notice",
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

  const isWorkspace = isWide && isStageReached && scenes.length > 0;

  function cardProps(scene: SceneRead, index: number): SceneImageCardProps {
    const shown = charactersOf(scene, project.cast);
    const withoutReference = shown.slice(CHARACTER_REFERENCE_BUDGET);
    return {
      scene,
      sceneNumber: index + 1,
      aspectRatio,
      onInvalidations: addInvalidations,
      isReference: false,
      imagePrompt: drafts.getValue(scene, "image_prompt"),
      isDirty: drafts.isDirty(scene.id),
      isSaving: drafts.isSaving(scene.id),
      isApproving: approvingIds.has(scene.id),
      isRegenerating: regeneratingIds.has(scene.id),
      isLocked: !isStageReached || isFrozen,
      error: drafts.getSaveError(scene.id) ?? sceneErrors[scene.id] ?? null,
      summary: (
        <div className="flex flex-col gap-2">
          <CharacterChips characters={shown} showReferenceCounts />
          {project.series_id && (
            <SceneLocation
              seriesId={project.series_id}
              scene={scene}
              locations={locations}
              isDisabled={
                !isStageReached || isFrozen || scene.current_image?.status === "generating"
              }
              onChange={async (locationId) => {
                const result = await saveScene(scene.id, { location_id: locationId });
                addInvalidations(result.invalidations);
              }}
            />
          )}
          {withoutReference.length > 0 && (
            <p className="text-xs text-accent-strong">
              {messages.episodeStoryboard.referenceLimit(
                CHARACTER_REFERENCE_BUDGET,
                formatList(
                  withoutReference.map((character) => character.name),
                  locale,
                ),
              )}
            </p>
          )}
          {!isWorkspace && scene.lines[0] && (
            <p className="line-clamp-2 text-sm text-muted-strong">
              <span className="font-medium text-muted-strong">
                {speakerOf(scene.lines[0], project.cast)?.name ?? messages.character.narrator}:
              </span>{" "}
              {scene.lines[0].text}
            </p>
          )}
        </div>
      ),
      versionHistory: (
        <ImageVersionHistory
          projectId={projectId}
          scene={scene}
          sceneNumber={index + 1}
          aspectRatio={aspectRatio}
          isDisabled={
            !isStageReached ||
            isFrozen ||
            scene.script_status !== "approved" ||
            scene.current_image?.status === "generating"
          }
          isInitiallyOpen={isWorkspace}
          onRestored={handleRestored}
        />
      ),
      onPromptChange: (value) => drafts.setField(scene, "image_prompt", value),
      onSavePrompt: () => void drafts.save(scene.id).catch(() => undefined),
      onDiscardPrompt: () => drafts.discard(scene.id),
      onApprove: () => {
        setSceneError(scene.id, null);
        approvingIds
          .run(scene.id, () => approveImage.mutateAsync(scene.id))
          .catch((error: unknown) => setSceneError(scene.id, error));
      },
      onEdit: (instruction) =>
        editImage.mutateAsync({ sceneId: scene.id, instruction }).catch((error: unknown) => {
          setSceneError(scene.id, error);
          throw error;
        }),
      onUpload: (file, hasLikenessConsent) =>
        uploadImage
          .mutateAsync({ sceneId: scene.id, file, hasLikenessConsent })
          .catch((error: unknown) => {
            setSceneError(scene.id, error);
            throw error;
          }),
      onRegenerate: (reason) => {
        setSceneError(scene.id, null);
        regeneratingIds
          .run(scene.id, () => regenerateImage.mutateAsync({ sceneId: scene.id, reason }))
          .catch((error: unknown) => setSceneError(scene.id, error));
      },
      onEnlarge: () => {
        const image = scene.current_image;
        if (image?.file_url) {
          setLightbox({
            fileUrl: image.file_url,
            alt: messages.image.alt(index + 1, image.version),
            title: messages.lightbox.title(index + 1),
          });
        }
      },
    };
  }

  const approvePending = (
    <ApprovePendingButton project={project} kind="images" isDisabled={drafts.hasUnsavedChanges} />
  );
  const notices = (
    <>
      {!isStageReached && scenes.length > 0 && (
        <Alert tone="warning">
          <p>{messages.storyboard.notReached}</p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {isStageReached && project.stage !== "storyboard" && !isFrozen && (
        <PastStageNotice
          projectId={project.id}
          text={messages.storyboard.pastStage(messages.stage[project.stage])}
        />
      )}
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />

      {unready.length > 0 && (
        <Alert tone="warning" title={messages.episodeStoryboard.unreadyTitle}>
          <p>
            {messages.episodeStoryboard.unreadyBody(
              formatList(
                unready.map((character) => character.name),
                locale,
              ),
            )}
          </p>
          {project.series_id && (
            <Link
              href={routes.series(project.series_id).characters}
              className={`mt-1 ${INLINE_LINK_CLASSES}`}
            >
              {messages.episodes.goToCharacters}
            </Link>
          )}
        </Alert>
      )}
    </>
  );
  const generateLabel = hasTwoCandidates(project)
    ? messages.storyboard.twoCandidates(messages.episodeStoryboard.generateButton(lacking.length))
    : messages.episodeStoryboard.generateButton(lacking.length);
  const generateButton = (
    <Button
      variant="primary"
      onClick={() => generateImages.mutate(false, { onError: (error) => setPageError(error) })}
      isLoading={generateImages.isPending}
      disabled={drafts.hasUnsavedChanges}
    >
      {generateImages.isPending ? messages.common.starting : generateLabel}
    </Button>
  );
  const canGenerate = isStageReached && !isFrozen && lacking.length > 0;
  usePageCommands(
    canGenerate && !drafts.hasUnsavedChanges && !generateImages.isPending
      ? [
          {
            id: "generate-images",
            group: "actions",
            label: generateLabel,
            icon: "image",
            run: () => generateImages.mutate(false, { onError: (error) => setPageError(error) }),
          },
        ]
      : [],
  );
  const lightboxView = <ImageLightbox image={lightbox} onClose={() => setLightbox(null)} />;

  if (isWorkspace) {
    const toolbar = (
      <>
        <p className="min-w-0 flex-1 truncate text-xs text-muted">
          {messages.episodeStoryboard.intro}
        </p>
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
            text: scene.lines[0]?.text ?? "",
            meta: (
              <RowMeta
                label={
                  charactersOf(scene, project.cast)
                    .map((character) => character.name)
                    .join(", ") || undefined
                }
                durationMs={durationMs}
                version={scene.current_image?.version}
              />
            ),
          })}
          sceneActions={
            <>
              {canGenerate && (
                <>
                  <p className="text-xs text-muted-strong">
                    {messages.episodeStoryboard.generateBody(lacking.length)}
                  </p>
                  {generateButton}
                </>
              )}
              {approvePending}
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
              workspace={{
                args,
                toolbar,
                notices,
                caption: <DialogueCaption scene={args.scene} cast={project.cast} />,
              }}
            />
          )}
        />
        {lightboxView}
      </>
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6 pb-28">
        <StageHeader
          title={messages.storyboard.heading}
          intro={messages.episodeStoryboard.intro}
          actions={approvePending}
        />

        {notices}

        {canGenerate && (
          <Card className="flex flex-wrap items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <h3 className="text-base font-semibold">
                {messages.episodeStoryboard.generateTitle}
              </h3>
              <p className="text-sm text-muted-strong">
                {messages.episodeStoryboard.generateBody(lacking.length)}
              </p>
            </div>
            {generateButton}
          </Card>
        )}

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

        {lightboxView}
      </div>
    </CardPage>
  );
}

/** An episode scene's dialogue under its image: who says what, in order. */
export function DialogueCaption({ scene, cast }: { scene: SceneRead; cast: CharacterRead[] }) {
  const messages = useMessages();
  return scene.lines.length > 0 ? (
    <ol className="flex flex-col gap-1">
      {scene.lines.map((line) => (
        <li key={line.id}>
          <span className="font-medium text-foreground">
            {speakerOf(line, cast)?.name ?? messages.character.narrator}:
          </span>{" "}
          {line.text}
        </li>
      ))}
    </ol>
  ) : (
    <p className="text-muted">{messages.episodeScript.noLines}</p>
  );
}
