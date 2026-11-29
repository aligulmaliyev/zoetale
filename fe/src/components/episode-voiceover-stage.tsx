"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";

import { ApprovePendingButton } from "@/components/approve-pending-button";
import { CharacterAvatar } from "@/components/character-avatar";
import { DialoguePlayAll } from "@/components/dialogue-play-all";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { LineAudioRow } from "@/components/line-audio-row";
import { MediaVersionList } from "@/components/media-version-list";
import { ASPECT_LAYOUTS, toAspectRatio } from "@/components/scene-image-card";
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
  VersionBadge,
  WORKSPACE_MEDIA_QUERY,
  WarningBadge,
  WorkspaceCentre,
  WorkspaceContinueButton,
  WorkspaceInspector,
  WorkspaceNotes,
  assetTone,
  combinedTone,
  toneLabel,
  useWorkspaceKeys,
  type WorkspaceNote,
  type WorkspaceSceneArgs,
} from "@/components/stage-workspace";
import { SpeechFlag, isSpeechFlagged } from "@/components/speech-review-notes";
import { StatusBadge } from "@/components/status-badge";
import { VoiceReplacementNotice, replacedVoices } from "@/components/voice-replacement-notice";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { MediaImage } from "@/components/ui/media-image";
import { useToast } from "@/components/ui/toast";
import {
  useApproveLineAudio,
  useApproveSceneLines,
  useLineAudioVersions,
  useRegenerateLineAudio,
  useRestoreLineAudio,
} from "@/hooks/use-episode";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePauseOtherAudio } from "@/hooks/use-pause-other-audio";
import { usePendingIds } from "@/hooks/use-pending-ids";
import {
  latestProjectAfterApprovals,
  useAdvanceProject,
  useProjectEstimates,
  useVoiceNames,
} from "@/hooks/use-project";
import { useVoiceReplacements } from "@/hooks/use-series";
import { useGenerateAudio } from "@/hooks/use-voiceover";
import { useMessages } from "@/i18n/locale-provider";
import type { InvalidationRead, ProjectRead, SceneRead } from "@/lib/api-client";
import {
  allLines,
  isLineAudioApproved,
  isSceneDialogueApproved,
  needsLineAudio,
  speakerOf,
} from "@/lib/dialogue";
import { canMakeAudio, isStageBefore } from "@/lib/stage-gates";
import { routes } from "@/lib/routes";

/** The Voiceover page of an episode: one audio per dialogue line, spoken by its character. */
export function EpisodeVoiceoverEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const projectId = project.id;
  const scenes = project.scenes;
  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const queryClient = useQueryClient();
  const router = useRouter();

  const [pageError, setPageError] = useState<unknown>(null);
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const addInvalidations = (added: InvalidationRead[]) =>
    setInvalidations((current) => mergeInvalidations(current, added));
  const { dismissToast, showToast } = useToast();
  const [itemErrors, setItemErrors] = useState<Record<string, unknown>>({});
  const [playingLineId, setPlayingLineId] = useState<string | null>(null);
  const [isContinuing, setIsContinuing] = useState(false);

  usePauseOtherAudio();
  const { activeJobs, isPolling } = useJobPolling(projectId);
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const voiceReplacements = useVoiceReplacements(
    project.series_id === null ? null : { seriesId: project.series_id },
  );
  const generateAudio = useGenerateAudio(projectId);
  const regenerate = useRegenerateLineAudio(projectId);
  const approve = useApproveLineAudio(projectId);
  const approveScene = useApproveSceneLines(projectId);
  const advance = useAdvanceProject(projectId);
  const estimates = useProjectEstimates(projectId);
  const linePrice = (sceneId: string, lineId: string) =>
    estimates.data?.scenes.find((item) => item.scene_id === sceneId)?.line_usd[lineId] ?? null;
  const approvingIds = usePendingIds();
  const regeneratingIds = usePendingIds();

  const lines = allLines(scenes);
  const lacking = lines.filter(needsLineAudio);
  const approvedCount = lines.filter(isLineAudioApproved).length;
  const isFrozen = project.stage === "completed";
  const isStageReached = canMakeAudio(project.stage);
  const isLocked = !isStageReached || isFrozen;
  const castIds = new Set(project.cast.map((character) => character.id));
  // The narrator's and the cast's replaced voices: the ones this episode speaks with.
  const castReplacements = voiceReplacements.replacements.filter(
    (item) => item.character_id === null || castIds.has(item.character_id),
  );
  const voiceName = useVoiceNames(project.language, [
    project.voice_name,
    ...project.cast.map((character) => character.voice_name),
    ...replacedVoices(castReplacements),
  ]);

  function setItemError(id: string, error: unknown) {
    setItemErrors((errors) => ({ ...errors, [id]: error }));
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("episode-voiceover-stage-notice");
    try {
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest || latest.scenes.length === 0 || !latest.scenes.every(isSceneDialogueApproved)) {
        showToast({
          id: "episode-voiceover-stage-notice",
          tone: "info",
          message: messages.voiceover.continueNeedsReview,
          duration: 0,
        });
        return;
      }
      await advance.mutateAsync();
      router.push(routes.project(projectId).animation);
    } catch (error) {
      setPageError(error);
    } finally {
      setIsContinuing(false);
    }
  }

  function pendingCountOf(scene: SceneRead) {
    return scene.lines.filter((line) => line.current_audio?.status === "pending_approval").length;
  }

  function approveSceneLines(scene: SceneRead) {
    approvingIds
      .run(scene.id, () => approveScene.mutateAsync(scene.id))
      .catch((error: unknown) => setItemError(scene.id, error));
  }

  function approveSceneButton(scene: SceneRead, className = "") {
    const pendingCount = pendingCountOf(scene);
    return (
      pendingCount > 0 &&
      !isLocked && (
        <Button
          size="sm"
          variant="accent"
          className={className}
          data-shortcut="approve-all"
          onClick={() => approveSceneLines(scene)}
          isLoading={approvingIds.has(scene.id)}
        >
          {messages.episodeVoiceover.approveScene(pendingCount)}
        </Button>
      )
    );
  }

  function sceneError(scene: SceneRead) {
    return (
      itemErrors[scene.id] !== undefined &&
      itemErrors[scene.id] !== null && (
        <ErrorAlert error={itemErrors[scene.id]} onDismiss={() => setItemError(scene.id, null)} />
      )
    );
  }

  function lineRows(scene: SceneRead) {
    return (
      <ol className="flex flex-col gap-1 divide-y divide-border">
        {scene.lines.map((line, lineIndex) => (
          <li key={line.id} className="pt-1 first:pt-0">
            <LineAudioRow
              projectId={project.id}
              line={line}
              lineNumber={lineIndex + 1}
              speaker={speakerOf(line, project.cast)}
              isLocked={isLocked}
              isPlaying={playingLineId === line.id}
              isApproving={approvingIds.has(line.id)}
              isRegenerating={regeneratingIds.has(line.id)}
              priceUsd={linePrice(scene.id, line.id)}
              error={itemErrors[line.id] ?? null}
              onApprove={() => {
                setItemError(line.id, null);
                approvingIds
                  .run(line.id, () => approve.mutateAsync(line.id))
                  .catch((error: unknown) => setItemError(line.id, error));
              }}
              onRegenerate={(reason) => {
                setItemError(line.id, null);
                regeneratingIds
                  .run(line.id, () => regenerate.mutateAsync({ lineId: line.id, reason }))
                  .catch((error: unknown) => setItemError(line.id, error));
              }}
            />
          </li>
        ))}
      </ol>
    );
  }

  const approvePending = <ApprovePendingButton project={project} kind="audio" />;
  const notices = (
    <>
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
      {!isStageReached && scenes.length > 0 && (
        <Alert tone="warning">
          <p>{messages.episodeVoiceover.notReached}</p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {project.stage === "storyboard" && <Alert tone="info">{messages.voiceover.parallel}</Alert>}
      {!isStageBefore(project.stage, "voiceover") && project.stage !== "voiceover" && !isFrozen && (
        <PastStageNotice
          projectId={project.id}
          text={messages.voiceover.pastStage(messages.stage[project.stage])}
        />
      )}
      <VoiceReplacementNotice
        replacements={castReplacements}
        isDismissing={voiceReplacements.isDismissing}
        dismissError={voiceReplacements.dismissError}
        onDismiss={voiceReplacements.dismiss}
        voiceName={voiceName}
      />
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
    </>
  );
  function voices(isNarrow: boolean) {
    return (
      <>
        <div>
          <h3 className="text-base font-semibold">{messages.episodeVoiceover.voicesTitle}</h3>
          <p className="text-sm text-muted-strong">{messages.episodeVoiceover.voicesBody}</p>
        </div>
        <ul className={`grid gap-2 ${isNarrow ? "" : "sm:grid-cols-2 lg:grid-cols-3"}`}>
          <li className="flex items-center gap-3 rounded-control border border-border p-2">
            <CharacterAvatar character={null} size="sm" />
            <span className="flex min-w-0 flex-col">
              <span className="text-sm font-medium">{messages.episodeVoiceover.narratorVoice}</span>
              <span className="truncate font-mono text-xs text-muted">
                {voiceName(project.voice_name)}
              </span>
            </span>
          </li>
          {project.cast.map((character) => (
            <li key={character.id}>
              <Link
                href={routes.series(character.series_id).character(character.id)}
                className={`flex items-center gap-3 rounded-control border border-border p-2 hover:bg-surface-subtle ${FOCUS_RING}`}
              >
                <CharacterAvatar character={character} size="sm" />
                <span className="flex min-w-0 flex-col">
                  <span className="text-sm font-medium">{character.name}</span>
                  <span className="truncate font-mono text-xs text-muted">
                    {voiceName(character.voice_name)}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </>
    );
  }
  const canGenerate = isStageReached && !isFrozen && lacking.length > 0;
  function generateMissing() {
    generateAudio.mutate(false, {
      onSuccess: (jobs) =>
        showToast({
          id: "episode-voiceover-stage-notice",
          tone: "info",
          message: messages.episodeVoiceover.queued(jobs.length),
          duration: 0,
        }),
      onError: (error) => setPageError(error),
    });
  }
  usePageCommands(
    canGenerate && !generateAudio.isPending
      ? [
          {
            id: "generate-audio",
            group: "actions",
            label: messages.episodeVoiceover.generateButton(lacking.length),
            icon: "mic",
            run: generateMissing,
          },
        ]
      : [],
  );
  const generateButton = (
    <Button variant="primary" onClick={generateMissing} isLoading={generateAudio.isPending}>
      {generateAudio.isPending
        ? messages.common.starting
        : messages.episodeVoiceover.generateButton(lacking.length)}
    </Button>
  );
  const playingSceneId =
    scenes.find((scene) => scene.lines.some((line) => line.id === playingLineId))?.id ?? null;

  if (isWide && isStageReached && scenes.length > 0) {
    const toolbar = (
      <>
        <p className="min-w-0 flex-1 truncate text-xs text-muted">
          {messages.episodeVoiceover.intro}
        </p>
        {project.stage === "voiceover" && (
          <WorkspaceContinueButton
            label={messages.voiceover.continue}
            busyLabel={messages.voiceover.continuing}
            isAllApproved={lines.length > 0 && approvedCount === lines.length}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
          />
        )}
      </>
    );
    return (
      <StageWorkspace
        project={project}
        tones={scenes.map((scene) =>
          combinedTone(scene.lines.map((line) => assetTone(line.current_audio))),
        )}
        noneLabel={messages.workspace.noAudio}
        row={(scene) => {
          const done = scene.lines.filter(isLineAudioApproved).length;
          return {
            text: scene.lines[0]?.text ?? "",
            meta: (
              <RowMeta
                label={`${messages.workspace.lineCount(scene.lines.length)} · ${done} / ${scene.lines.length}`}
              />
            ),
            trailing: (
              <SpeechFlag
                isFlagged={scene.lines.some((line) => isSpeechFlagged(line.current_audio))}
              />
            ),
          };
        }}
        sceneActions={
          <>
            {lines.length > 0 && (
              <DialoguePlayAll
                scenes={scenes}
                cast={project.cast}
                onPlayingLineChange={setPlayingLineId}
                isCompact
              />
            )}
            {canGenerate && (
              <>
                <p className="text-xs text-muted-strong">
                  {messages.episodeVoiceover.generateBody(lacking.length)}
                </p>
                {generateButton}
              </>
            )}
            {approvePending}
          </>
        }
        actionsLabel={messages.workspace.actions.voiceover}
        activeJobCount={activeJobs.length}
        statusExtra={<ToFinish projectId={project.id} stage="voiceover" />}
        keysHint={messages.workspace.keysHints.episodeVoiceover}
        followSceneId={playingSceneId}
        renderScene={(args) => (
          <EpisodeVoiceScene
            key={args.scene.id}
            args={args}
            aspectRatio={aspectRatio}
            toolbar={toolbar}
            notices={notices}
            lines={lineRows(args.scene)}
            voicesTab={voices(true)}
            error={sceneError(args.scene)}
            approveScene={approveSceneButton(args.scene)}
            canApproveScene={pendingCountOf(args.scene) > 0 && !isLocked}
            onApproveScene={() => approveSceneLines(args.scene)}
            isLocked={isLocked}
            onInvalidations={addInvalidations}
          />
        )}
      />
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6 pb-28">
        <StageHeader
          title={messages.voiceover.heading}
          intro={messages.episodeVoiceover.intro}
          actions={approvePending}
        />

        {notices}

        <section className="flex flex-col gap-3 border-y border-border py-5">
          {voices(false)}
        </section>

        {canGenerate && (
          <Card className="flex flex-wrap items-center gap-3 p-4">
            <div className="min-w-0 flex-1">
              <h3 className="text-base font-semibold">{messages.episodeVoiceover.generateTitle}</h3>
              <p className="text-sm text-muted-strong">
                {messages.episodeVoiceover.generateBody(lacking.length)}
              </p>
            </div>
            {generateButton}
          </Card>
        )}

        {lines.length > 0 && (
          <DialoguePlayAll
            scenes={scenes}
            cast={project.cast}
            onPlayingLineChange={setPlayingLineId}
          />
        )}

        {scenes.length === 0 ? (
          <StageEmptyState
            title={messages.voiceover.noScenesTitle}
            body={messages.voiceover.noScenesBody}
            action={<StageLink projectId={projectId} stage="script" />}
          />
        ) : (
          <ol className="flex flex-col gap-4">
            {scenes.map((scene, index) => {
              const image = scene.current_image;
              return (
                <li key={scene.id}>
                  <Card
                    data-scene-card=""
                    tabIndex={-1}
                    className="flex flex-col gap-3 p-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus sm:p-4"
                  >
                    <header className="flex flex-wrap items-center gap-3">
                      <div
                        className={`${ASPECT_LAYOUTS[aspectRatio].frameClassName} w-20 max-w-20 shrink-0 overflow-hidden rounded-control bg-surface-subtle sm:max-w-20`}
                      >
                        {image?.file_url && (
                          <MediaImage
                            fileUrl={image.file_url}
                            alt={messages.audio.thumbnail(index + 1)}
                            sizes="80px"
                            isThumbnail
                            className="size-full object-cover"
                          />
                        )}
                      </div>
                      <h3 className="text-base font-semibold">
                        {messages.scene.heading(index + 1)}
                      </h3>
                      {scene.script_status !== "approved" && (
                        <StatusBadge status={scene.script_status} />
                      )}
                      {approveSceneButton(scene, "ml-auto")}
                    </header>
                    {scene.script_status !== "approved" && (
                      <p className="text-xs text-accent-strong">
                        {messages.episodeVoiceover.scriptNeedsReview}
                      </p>
                    )}
                    {sceneError(scene)}
                    {lineRows(scene)}
                  </Card>
                </li>
              );
            })}
          </ol>
        )}

        {lines.length > 0 && project.stage === "voiceover" && (
          <ContinueBar
            approvedCount={approvedCount}
            totalCount={lines.length}
            label={messages.voiceover.continue}
            busyLabel={messages.voiceover.continuing}
            isContinuing={isContinuing}
            isDisabled={isPolling}
            onContinue={() => void handleContinue()}
            extra={<ToFinish projectId={project.id} stage="voiceover" />}
          />
        )}
      </div>
    </CardPage>
  );
}

/** An episode scene in the Voiceover workspace: its image and every line with its audio. */
function EpisodeVoiceScene({
  args,
  aspectRatio,
  toolbar,
  notices,
  lines,
  voicesTab,
  error,
  approveScene,
  canApproveScene,
  onApproveScene,
  isLocked,
  onInvalidations,
}: {
  args: WorkspaceSceneArgs;
  aspectRatio: "16:9" | "9:16";
  toolbar: ReactNode;
  notices: ReactNode;
  lines: ReactNode;
  voicesTab: ReactNode;
  error: ReactNode;
  approveScene: ReactNode;
  canApproveScene: boolean;
  onApproveScene: () => void;
  isLocked: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}) {
  const messages = useMessages();
  const viewerRef = useRef<HTMLDivElement>(null);
  const { scene } = args;
  const sceneNumber = args.index + 1;
  const heading = messages.scene.heading(sceneNumber);
  const image = scene.current_image;
  const tone = combinedTone(scene.lines.map((line) => assetTone(line.current_audio)));
  const notes: WorkspaceNote[] = [];
  if (scene.script_status !== "approved") {
    notes.push({ text: messages.episodeVoiceover.scriptNeedsReview, isWarning: true });
  }
  if (scene.lines.some((line) => assetTone(line.current_audio) === "stale")) {
    notes.push({ text: messages.lineAudio.staleHint, isWarning: true });
  }

  useWorkspaceKeys({
    isActive: args.isSelected,
    onMove: args.selectOffset,
    onApprove: () => {
      if (canApproveScene) {
        onApproveScene();
      }
    },
    viewerRef,
  });

  return (
    <>
      <WorkspaceCentre heading={heading} toolbar={toolbar} notices={notices} lanes={args.lanes}>
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
          <div
            className={`${aspectRatio === "9:16" ? "aspect-[9/16] w-40" : "aspect-video w-full max-w-md"} mx-auto overflow-hidden rounded-control bg-media`}
          >
            {image?.file_url && (
              <MediaImage
                fileUrl={image.file_url}
                alt={messages.audio.thumbnail(sceneNumber)}
                sizes="448px"
                className="size-full object-cover"
              />
            )}
          </div>
          <div ref={viewerRef} data-workspace-viewer="">
            {lines}
          </div>
        </div>
      </WorkspaceCentre>
      <WorkspaceInspector
        title={heading}
        status={
          tone !== "none" && tone !== "stale" ? (
            <StatusBadge status={tone} />
          ) : (
            <span className="text-2xs text-muted">
              {toneLabel(tone, messages.workspace.noAudio, messages)}
            </span>
          )
        }
        tab={args.tab}
        onTabChange={args.onTabChange}
        tabs={[
          { id: "voice", label: messages.workspace.tabs.voice, content: voicesTab },
          {
            id: "versions",
            label: messages.workspace.tabs.versions,
            content: (
              <LineVersions scene={scene} isLocked={isLocked} onInvalidations={onInvalidations} />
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
          (error || approveScene) && (
            <>
              {error}
              <div className="flex flex-wrap items-center justify-end gap-2">{approveScene}</div>
            </>
          )
        }
      />
    </>
  );
}

/** M36: the scene's lines (pick one) and every audio version of the picked line, each
 * playable, "Use this version" on finished older ones. */
function LineVersions({
  scene,
  isLocked,
  onInvalidations,
}: {
  scene: SceneRead;
  isLocked: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}) {
  const messages = useMessages();
  const [pickedId, setPickedId] = useState<string | null>(null);
  const line = scene.lines.find((item) => item.id === pickedId) ?? scene.lines[0] ?? null;
  const versions = useLineAudioVersions(line?.id ?? "", line !== null);
  const restore = useRestoreLineAudio(scene.project_id);
  if (line === null) {
    return <p className="text-xs text-muted">{messages.imageVersions.empty}</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      <ul aria-label={messages.mediaVersions.lines} className="flex flex-col gap-0.5 text-xs">
        {scene.lines.map((item, lineIndex) => (
          <li key={item.id}>
            <button
              type="button"
              aria-pressed={item.id === line.id}
              onClick={() => setPickedId(item.id)}
              className={`flex w-full items-center gap-2 rounded-control px-2 py-1 text-left ${FOCUS_RING} ${
                item.id === line.id
                  ? "bg-surface-subtle text-foreground"
                  : "text-muted-strong hover:bg-surface-subtle"
              }`}
            >
              <span className="timecode text-muted">{lineIndex + 1}.</span>
              <span className="min-w-0 flex-1 truncate">{item.text}</span>
              <VersionBadge version={item.current_audio?.version} />
            </button>
          </li>
        ))}
      </ul>
      <MediaVersionList
        kind="audio"
        versions={versions}
        restoringId={restore.isPending ? restore.variables.assetId : null}
        restoreError={restore.error}
        onDismissError={() => restore.reset()}
        isDisabled={isLocked || line.current_audio?.status === "generating"}
        onRestore={(assetId) =>
          restore.mutate(
            { lineId: line.id, assetId },
            { onSuccess: (result) => onInvalidations(result.invalidations) },
          )
        }
      />
    </div>
  );
}
