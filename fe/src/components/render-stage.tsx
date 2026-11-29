"use client";

import Link from "next/link";
import { EpisodeMusicPicker } from "@/components/episode-music-picker";
import { FullPreviewPlayer } from "@/components/full-preview-player";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { MediaVersionList } from "@/components/media-version-list";
import { ProjectMusic } from "@/components/project-music";
import { useRef, useState, type ReactNode } from "react";

import { RenderProgress } from "@/components/render-progress";
import { RenderSummary } from "@/components/render-summary";
import { DubPanel } from "@/components/dub-panel";
import { PublishKitPanel } from "@/components/publish-kit-panel";
import { ShortsPanel } from "@/components/shorts-panel";
import { useFeature } from "@/hooks/use-platform";
import { toAspectRatio } from "@/components/scene-image-card";
import { StageHeader, StageLink, StageLoadError } from "@/components/stage-layout";
import { CardPage } from "@/components/stage-card-page";
import {
  RowMeta,
  StageWorkspace,
  VersionBadge,
  WORKSPACE_MEDIA_QUERY,
  WorkspaceCentre,
  WorkspaceInspector,
  assetTone,
  combinedTone,
  useWorkspaceKeys,
  type WorkspaceSceneArgs,
  type WorkspaceTab,
} from "@/components/stage-workspace";
import { EndCardNote } from "@/components/end-card-note";
import { VideoPlayer } from "@/components/video-player";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, INLINE_LINK_CLASSES, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Zoe } from "@/components/zoe";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { useProject, useVoices } from "@/hooks/use-project";
import {
  useApproveRender,
  useRenderVersions,
  useRestoreRender,
  useServerCapabilities,
  useStartRender,
} from "@/hooks/use-render";
import { useMessages } from "@/i18n/locale-provider";
import {
  type CaptionStyle,
  downloadUrl,
  type InvalidationRead,
  type ProjectRead,
} from "@/lib/api-client";
import {
  expectedRenderDurationMs,
  findRenderJob,
  renderBlockers,
  renderState,
  type RenderBlocker,
} from "@/lib/render";
import { isStageBefore } from "@/lib/stage-gates";
import { voiceLabel } from "@/lib/voiceover";
import { routes } from "@/lib/routes";

export function RenderStage({ projectId }: { projectId: string }) {
  const { data: project, isPending, error: loadError, refetch } = useProject(projectId);

  if (isPending) {
    return <RenderSkeleton />;
  }
  if (loadError) {
    return <StageLoadError error={loadError} onRetry={() => void refetch()} />;
  }
  return <RenderEditor project={project} />;
}

function RenderEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  // M43: features an admin switched off are not offered.
  const hasPublishKit = useFeature("publish_kit");
  const hasShorts = useFeature("shorts");
  const hasDubbing = useFeature("dubbing") && project.format !== "cartoon";
  const projectId = project.id;
  const render = project.current_render;
  const state = renderState(render);
  const aspectRatio = toAspectRatio(project.aspect_ratio);

  // Episodes default to their series' (or their own) subtitles setting.
  const [burnSubtitles, setBurnSubtitles] = useState(project.is_subtitles_enabled);
  const [captionStyle, setCaptionStyle] = useState<CaptionStyle>("plain");
  const [pageError, setPageError] = useState<unknown>(null);
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const [isConfirmingRerender, setIsConfirmingRerender] = useState(false);
  const [previewSceneId, setPreviewSceneId] = useState<string | null>(null);
  const [followSceneId, setFollowSceneId] = useState<string | null>(null);
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);

  const { activeJobs } = useJobPolling(projectId);
  const capabilities = useServerCapabilities();
  const voices = useVoices(project.tts_provider, project.language);
  const startRender = useStartRender(projectId);
  const approveRender = useApproveRender(projectId);

  const isStageReached = !isStageBefore(project.stage, "render");
  const blockers = renderBlockers(project);
  // A completed episode is frozen until it is reopened (the shell offers "Reopen").
  const isFrozen = project.format === "cartoon" && project.stage === "completed";
  const canStart = isStageReached && !isFrozen && blockers.length === 0 && !startRender.isPending;
  const canBurnSubtitles = capabilities.data
    ? capabilities.data.can_burn_subtitles
    : capabilities.isError
      ? false
      : null;
  const voice = voices.data?.find((item) => item.short_name === project.voice_name);

  function handleStart() {
    setPageError(null);
    startRender.mutate(
      { burnSubtitles: burnSubtitles && canBurnSubtitles === true, captionStyle },
      {
        onError: (error) => setPageError(error),
        onSettled: () => setIsConfirmingRerender(false),
      },
    );
  }

  function handleApprove() {
    setPageError(null);
    approveRender.mutate(undefined, { onError: (error) => setPageError(error) });
  }

  const isRendered = (state === "ready" || state === "approved") && Boolean(render?.file_url);
  usePageCommands([
    ...(canStart && state === "idle"
      ? [
          {
            id: "render",
            group: "actions" as const,
            label: messages.render.start,
            icon: "render" as const,
            run: handleStart,
          },
        ]
      : []),
    ...(canStart && (isRendered || state === "invalidated")
      ? [
          {
            id: "rerender",
            group: "actions" as const,
            label: messages.render.rerender,
            icon: "refresh" as const,
            run: () => (state === "approved" ? setIsConfirmingRerender(true) : handleStart()),
          },
        ]
      : []),
    ...(state === "ready" && !approveRender.isPending
      ? [
          {
            id: "approve-render",
            group: "actions" as const,
            label: messages.render.approve,
            icon: "check" as const,
            run: handleApprove,
          },
        ]
      : []),
  ]);

  const rerenderButton = (
    <Button
      onClick={() => (state === "approved" ? setIsConfirmingRerender(true) : handleStart())}
      isLoading={startRender.isPending}
      disabled={!canStart}
    >
      {startRender.isPending ? messages.common.starting : messages.render.rerender}
    </Button>
  );

  const notices = (
    <>
      {!isStageReached && state !== "invalidated" && (
        <Alert tone="warning">
          <p>{messages.render.notReached}</p>
          <div className="mt-1">
            <StageLink projectId={projectId} stage={project.stage} variant="inline" />
          </div>
        </Alert>
      )}
      {/* An episode's shell shows its own completed banner with "Reopen". */}
      {project.stage === "completed" && state === "approved" && project.format !== "cartoon" && (
        <div className="flex items-center gap-4">
          <Zoe pose="happy" size={72} />
          <div className="min-w-0 flex-1">
            <Alert tone="success" title={messages.render.completedTitle}>
              <p>{messages.render.completedBody}</p>
              <Link href={routes.projects} className={`mt-1 ${INLINE_LINK_CLASSES}`}>
                {messages.render.backToProjects}
              </Link>
            </Alert>
          </div>
        </div>
      )}
    </>
  );
  const pageErrorAlert = (
    <>
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
    </>
  );
  const renderStatus = (
    <>
      {state === "failed" && (
        <Alert tone="error" title={messages.render.failedTitle}>
          <p>{messages.render.failedReason(render?.error_message ?? null)}</p>
          <Button
            size="sm"
            variant="primary"
            className="mt-2"
            onClick={handleStart}
            isLoading={startRender.isPending}
            disabled={!canStart}
          >
            {startRender.isPending ? messages.common.starting : messages.common.retry}
          </Button>
        </Alert>
      )}

      {state === "invalidated" && (
        <InvalidatedNotice
          project={project}
          blockers={blockers}
          action={isStageReached ? rerenderButton : null}
        />
      )}

      {state === "rendering" && <RenderProgress job={findRenderJob(activeJobs, render)} />}
    </>
  );
  const approveButton = state === "ready" && (
    <Button variant="accent" onClick={handleApprove} isLoading={approveRender.isPending}>
      {approveRender.isPending ? messages.render.approving : messages.render.approve}
    </Button>
  );
  const downloadLink = isRendered && render?.file_url && (
    <a
      href={downloadUrl(render.file_url)}
      download
      aria-label={messages.render.downloadLabel(project.title)}
      className={buttonClasses("secondary")}
    >
      {messages.render.download}
    </a>
  );
  const startButton = state === "idle" && (
    <Button
      variant="primary"
      onClick={handleStart}
      isLoading={startRender.isPending}
      disabled={!canStart}
    >
      {startRender.isPending ? messages.common.starting : messages.render.start}
    </Button>
  );
  const music =
    project.music &&
    (project.format === "cartoon" ? (
      <EpisodeMusicPicker
        project={project}
        music={project.music}
        isDisabled={isFrozen || state === "rendering"}
      />
    ) : (
      <ProjectMusic project={project} music={project.music} isDisabled={state === "rendering"} />
    ));
  function summary(action: ReactNode) {
    return (
      <RenderSummary
        sceneCount={project.scenes.length}
        durationMs={expectedRenderDurationMs(project)}
        aspectRatio={project.aspect_ratio}
        resolution={project.video_resolution}
        voiceLabel={voice ? voiceLabel(voice) : project.voice_name}
        burnSubtitles={burnSubtitles}
        canBurnSubtitles={canBurnSubtitles}
        isDisabled={isFrozen || state === "rendering" || startRender.isPending}
        onBurnSubtitlesChange={setBurnSubtitles}
        captionStyle={captionStyle}
        onCaptionStyleChange={setCaptionStyle}
        action={action}
      />
    );
  }
  const dialogs = (
    <ConfirmDialog
      isOpen={isConfirmingRerender}
      title={messages.render.rerenderTitle}
      confirmLabel={messages.render.rerenderConfirm}
      confirmVariant="primary"
      isConfirming={startRender.isPending}
      onConfirm={handleStart}
      onCancel={() => setIsConfirmingRerender(false)}
    >
      {messages.render.rerenderBody}
    </ConfirmDialog>
  );

  if (isWide && project.scenes.length > 0) {
    const scenes = project.scenes;
    const needsRender = <p className="text-xs text-muted">{messages.workspace.needsRender}</p>;
    return (
      <>
        <StageWorkspace
          project={project}
          tones={scenes.map((scene) =>
            combinedTone([
              assetTone(scene.current_clip),
              ...(project.format === "cartoon"
                ? scene.lines.map((line) => assetTone(line.current_audio))
                : [assetTone(scene.current_audio)]),
            ]),
          )}
          noneLabel={messages.workspace.noClip}
          row={(scene, _index, durationMs) => ({
            text: project.format === "cartoon" ? (scene.lines[0]?.text ?? "") : scene.narration,
            meta: (
              <RowMeta
                label={messages.clipSource[scene.clip_source]}
                durationMs={durationMs}
                version={scene.current_clip?.version}
              />
            ),
          })}
          sceneActions={
            <>
              {startButton}
              {approveButton}
            </>
          }
          actionsLabel={messages.workspace.actions.render}
          activeJobCount={activeJobs.length}
          keysHint={messages.workspace.keysHints.render}
          onSelect={setPreviewSceneId}
          followSceneId={followSceneId}
          renderScene={(args) => (
            <RenderWorkspaceScene
              args={args}
              toolbar={
                <p className="min-w-0 flex-1 truncate text-xs text-muted">
                  {messages.render.intro}
                </p>
              }
              notices={
                <>
                  {notices}
                  {pageErrorAlert}
                </>
              }
              preview={
                <FullPreviewPlayer
                  project={project}
                  sceneId={previewSceneId}
                  onSceneChange={setFollowSceneId}
                  isBare
                />
              }
              output={
                <>
                  {renderStatus}
                  {isRendered && render?.file_url ? (
                    <section className="flex flex-col gap-2">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <h3 className="text-sm font-semibold">{messages.workspace.renderTitle}</h3>
                        <span className="text-xs text-muted">
                          {messages.render.version(render.version)}
                        </span>
                      </div>
                      <div
                        className={`mx-auto w-full ${aspectRatio === "9:16" ? "max-w-xs" : "max-w-3xl"}`}
                      >
                        <VideoPlayer
                          fileUrl={render.file_url}
                          aspectRatio={aspectRatio}
                          label={messages.render.playerLabel(project.title)}
                        />
                      </div>
                      {render.has_end_card && <EndCardNote />}
                      {state === "ready" && <ReadyNote text={messages.render.readyBody} />}
                    </section>
                  ) : (
                    state === "idle" && (
                      <p className="text-sm text-muted">{messages.workspace.noRender}</p>
                    )
                  )}
                </>
              }
              tabs={[
                {
                  id: "render",
                  label: messages.workspace.tabs.render,
                  content: (
                    <>
                      {summary(undefined)}
                      {music}
                    </>
                  ),
                },
                ...(hasPublishKit
                  ? [
                      {
                        id: "publish",
                        label: messages.workspace.tabs.publish,
                        content: isRendered ? (
                          <PublishKitPanel projectId={projectId} />
                        ) : (
                          needsRender
                        ),
                      },
                    ]
                  : []),
                {
                  id: "more",
                  label: messages.workspace.tabs.more,
                  badge: <VersionBadge version={render?.version} />,
                  content: (
                    <MoreSections
                      sections={[
                        ...(hasShorts
                          ? [
                              {
                                id: "shorts",
                                label: messages.workspace.tabs.shorts,
                                content: isRendered ? (
                                  <ShortsPanel project={project} />
                                ) : (
                                  needsRender
                                ),
                              },
                            ]
                          : []),
                        ...(hasDubbing
                          ? [
                              {
                                id: "dub",
                                label: messages.workspace.tabs.dub,
                                content: isRendered ? <DubPanel project={project} /> : needsRender,
                              },
                            ]
                          : []),
                        {
                          id: "versions",
                          label: messages.workspace.tabs.versions,
                          content: (
                            <RenderVersions
                              projectId={projectId}
                              isDisabled={isFrozen || render?.status === "generating"}
                              onInvalidations={(added) =>
                                setInvalidations((current) => mergeInvalidations(current, added))
                              }
                            />
                          ),
                        },
                      ]}
                    />
                  ),
                },
              ]}
              footer={
                <div className="flex flex-wrap items-center justify-end gap-2">
                  {downloadLink}
                  {(isRendered || state === "invalidated") && !isFrozen && rerenderButton}
                  {startButton}
                  {approveButton}
                </div>
              }
            />
          )}
        />
        {dialogs}
      </>
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6">
        <StageHeader title={messages.render.heading} intro={messages.render.intro} />

        {notices}
        <FullPreviewPlayer project={project} />
        {pageErrorAlert}
        {renderStatus}

        {isRendered && render?.file_url && (
          <Card className="flex flex-col gap-4 p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold">{messages.render.readyTitle}</h3>
              <span className="text-xs text-muted">{messages.render.version(render.version)}</span>
            </div>
            <VideoPlayer
              fileUrl={render.file_url}
              aspectRatio={aspectRatio}
              label={messages.render.playerLabel(project.title)}
            />
            {render.has_end_card && <EndCardNote />}
            {state === "ready" && <ReadyNote text={messages.render.readyBody} />}
            <div className="flex flex-wrap gap-2">
              {approveButton}
              {downloadLink}
              {!isFrozen && rerenderButton}
            </div>
          </Card>
        )}

        {isRendered && (
          <>
            {hasPublishKit && <PublishKitPanel projectId={projectId} />}
            {hasShorts && <ShortsPanel project={project} />}
            {hasDubbing && <DubPanel project={project} />}
          </>
        )}

        {music}

        {summary(startButton || undefined)}

        {dialogs}
      </div>
    </CardPage>
  );
}

/** The Render stage on wide screens: the whole-video preview and the final video in the
 * middle (the scene list jumps the preview), the render's settings and what follows it on the
 * right. Not keyed by scene, so the players keep playing while scenes are picked. */
function RenderWorkspaceScene({
  args,
  toolbar,
  notices,
  preview,
  output,
  tabs,
  footer,
}: {
  args: WorkspaceSceneArgs;
  toolbar: ReactNode;
  notices: ReactNode;
  preview: ReactNode;
  output: ReactNode;
  tabs: WorkspaceTab[];
  footer: ReactNode;
}) {
  const messages = useMessages();
  const viewerRef = useRef<HTMLDivElement>(null);
  useWorkspaceKeys({ isActive: args.isSelected, onMove: args.selectOffset, viewerRef });
  return (
    <>
      <WorkspaceCentre
        heading={messages.render.heading}
        toolbar={toolbar}
        notices={notices}
        lanes={args.lanes}
      >
        <div ref={viewerRef} data-workspace-viewer="">
          {preview}
        </div>
        {output}
      </WorkspaceCentre>
      <WorkspaceInspector
        title={messages.render.heading}
        subtitle={messages.workspace.previewAtScene(args.index + 1)}
        tab={args.tab}
        onTabChange={args.onTabChange}
        tabs={tabs}
        footer={footer}
      />
    </>
  );
}

interface InvalidatedNoticeProps {
  project: ProjectRead;
  blockers: RenderBlocker[];
  action: ReactNode;
}

/** Why the rendered video is out of date, and what to do about it. */
function InvalidatedNotice({ project, blockers, action }: InvalidatedNoticeProps) {
  const messages = useMessages();
  // The project moved back to the earliest stage that is no longer complete.
  const stageToFix = isStageBefore(project.stage, "render") ? project.stage : null;
  return (
    <Alert tone="warning" title={messages.render.invalidatedTitle}>
      {blockers.length === 0 ? (
        <>
          <p>{messages.render.invalidatedScenesChanged}</p>
          <p className="mt-1">{messages.render.invalidatedRerender}</p>
        </>
      ) : (
        <>
          <p>{messages.render.invalidatedBlockers}</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {blockers.map((blocker) => (
              <li key={`${blocker.sceneNumber}-${blocker.item}`}>
                {messages.render.blocker[blocker.item](blocker.sceneNumber)}
              </li>
            ))}
          </ul>
          {stageToFix && (
            <div className="mt-2">
              <StageLink projectId={project.id} stage={stageToFix} variant="inline" />
            </div>
          )}
        </>
      )}
      {action && <div className="mt-2">{action}</div>}
    </Alert>
  );
}

/** M45: a finished render waiting for approval, with Zoe pleased about it. */
function ReadyNote({ text }: { text: string }) {
  return (
    <div className="flex items-center gap-3">
      <Zoe pose="happy" size={64} />
      <p className="min-w-0 flex-1 text-sm text-muted-strong">{text}</p>
    </div>
  );
}

function RenderSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-4">
      <Card className="aspect-video w-full animate-pulse bg-surface-subtle" />
      <Card className="h-32 animate-pulse" />
    </div>
  );
}

/** M36: every render, newest first, each playable, "Use this version" on finished older ones. */
function RenderVersions({
  projectId,
  isDisabled,
  onInvalidations,
}: {
  projectId: string;
  isDisabled: boolean;
  onInvalidations: (items: InvalidationRead[]) => void;
}) {
  const versions = useRenderVersions(projectId, true);
  const restore = useRestoreRender(projectId);
  return (
    <MediaVersionList
      kind="video"
      versions={versions}
      restoringId={restore.isPending ? restore.variables : null}
      restoreError={restore.error}
      onDismissError={() => restore.reset()}
      isDisabled={isDisabled}
      onRestore={(assetId) =>
        restore.mutate(assetId, { onSuccess: (result) => onInvalidations(result.invalidations) })
      }
    />
  );
}

/** M36: the Render inspector's "More" tab: Shorts, Dub, and Versions behind one row of
 * buttons, so the tab bar keeps three tabs. */
function MoreSections({
  sections,
}: {
  sections: { id: string; label: string; content: ReactNode }[];
}) {
  const messages = useMessages();
  const [chosenId, setChosenId] = useState(sections[0]?.id ?? "");
  const chosen = sections.find((section) => section.id === chosenId) ?? sections[0];
  return (
    <div className="flex flex-col gap-3">
      <div
        role="group"
        aria-label={messages.workspace.tabs.moreSections}
        className="flex flex-wrap gap-1 rounded-control bg-surface-inset p-0.5"
      >
        {sections.map((section) => (
          <Button
            key={section.id}
            size="sm"
            variant={section.id === chosen?.id ? "secondary" : "ghost"}
            aria-pressed={section.id === chosen?.id}
            onClick={() => setChosenId(section.id)}
            className="flex-1"
          >
            {section.label}
          </Button>
        ))}
      </div>
      {chosen?.content}
    </div>
  );
}
