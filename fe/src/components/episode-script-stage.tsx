"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";

import { AddSceneForm } from "@/components/add-scene-form";
import { CastManager } from "@/components/cast-manager";
import { EpisodeSceneEditor } from "@/components/episode-scene-editor";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { LimitHint } from "@/components/limit-hint";
import { ScriptAssistant } from "@/components/script-assistant";
import { StoryOutline } from "@/components/story-outline";
import {
  ContinueBar,
  PastStageNotice,
  StageEmptyState,
  StageHeader,
} from "@/components/stage-layout";
import { CardPage } from "@/components/stage-card-page";
import { scriptTone } from "@/components/script-workspace";
import {
  RowMeta,
  StageWorkspace,
  WORKSPACE_MEDIA_QUERY,
  WorkspaceContinueButton,
} from "@/components/stage-workspace";
import { ScriptSourcePicker } from "@/components/script-source-picker";
import { useReportUnsavedChanges } from "@/components/unsaved-changes";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useJob, useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import { usePendingIds } from "@/hooks/use-pending-ids";
import {
  latestProjectAfterApprovals,
  useAddScene,
  useAdvanceProject,
  useApproveAllScenes,
  useApproveScene,
  useDeleteScene,
  useGenerateScript,
  useReorderScene,
} from "@/hooks/use-project";
import { useSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type {
  ScriptGenerate,
  InvalidationRead,
  ProjectRead,
  SceneCreate,
  SceneRead,
} from "@/lib/api-client";
import { routes } from "@/lib/routes";

/** Regenerating replaces every scene, so it is offered only while nothing depends on them. */
function canRegenerateEpisodeScript(scenes: SceneRead[]) {
  return scenes.every(
    (scene) =>
      scene.script_status !== "approved" &&
      scene.current_image === null &&
      scene.lines.every((line) => line.current_audio === null),
  );
}

function isSceneApproved(scene: SceneRead) {
  return scene.script_status === "approved" && scene.lines.length > 0;
}

/** The Script page of an episode: scenes with characters shown and dialogue lines. */
export function EpisodeScriptEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const series = useSeries(project.series_id);
  const projectId = project.id;
  const scenes = project.scenes;
  const queryClient = useQueryClient();
  const router = useRouter();
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const [pageError, setPageError] = useState<unknown>(null);
  const { dismissToast, showToast } = useToast();
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  const [dirtySceneIds, setDirtySceneIds] = useState<ReadonlySet<string>>(new Set());
  const [isContinuing, setIsContinuing] = useState(false);
  const [isConfirmingRegenerate, setIsConfirmingRegenerate] = useState(false);
  const [scriptJobId, setScriptJobId] = useState<string | null>(null);

  const { activeJobs } = useJobPolling(projectId);
  const scriptJob = useJob(scriptJobId);
  const generateScript = useGenerateScript(projectId);
  const approveScene = useApproveScene(projectId);
  const approveAll = useApproveAllScenes(projectId);
  const advance = useAdvanceProject(projectId);
  const addScene = useAddScene(projectId);
  const reorderScene = useReorderScene(projectId);
  const deleteScene = useDeleteScene(projectId);
  const approvingIds = usePendingIds();

  const hasUnsavedChanges = dirtySceneIds.size > 0;
  useReportUnsavedChanges(hasUnsavedChanges);

  const isGenerating =
    generateScript.isPending || activeJobs.some((job) => job.job_type === "generate_script");
  const isFrozen = project.stage === "completed";
  const isRenderGenerating = project.current_render?.status === "generating";
  const isLocked = isGenerating || isFrozen || isRenderGenerating;
  const approvedCount = scenes.filter(isSceneApproved).length;
  const canApproveAll = scenes.some(
    (scene) => scene.script_status !== "approved" && scene.lines.length > 0,
  );

  const addInvalidations = useCallback((added: InvalidationRead[]) => {
    setInvalidations((current) => mergeInvalidations(current, added));
  }, []);

  const handleDirtyChange = useCallback((sceneId: string, isDirty: boolean) => {
    setDirtySceneIds((ids) => {
      if (ids.has(sceneId) === isDirty) {
        return ids;
      }
      const next = new Set(ids);
      if (isDirty) {
        next.add(sceneId);
      } else {
        next.delete(sceneId);
      }
      return next;
    });
  }, []);

  function handleGenerate(source?: ScriptGenerate) {
    setIsConfirmingRegenerate(false);
    setPageError(null);
    setScriptJobId(null);
    generateScript.mutate(source, {
      onSuccess: (job) => setScriptJobId(job.id),
      onError: (error) => setPageError(error),
    });
  }

  function handleApprove(sceneId: string) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: null }));
    approvingIds
      .run(sceneId, () => approveScene.mutateAsync(sceneId))
      .catch((error: unknown) => setSceneErrors((errors) => ({ ...errors, [sceneId]: error })));
  }

  function handleReorder(scene: SceneRead, position: number) {
    setPageError(null);
    reorderScene.mutate(
      { sceneId: scene.id, position },
      {
        onSuccess: (result) => addInvalidations(result.invalidations),
        onError: (error) => setPageError(error),
      },
    );
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("episode-script-stage-notice");
    try {
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      if (!latest?.scenes.every(isSceneApproved)) {
        showToast({
          id: "episode-script-stage-notice",
          tone: "info",
          message: messages.script.continueNeedsReview,
          duration: 0,
        });
        return;
      }
      await advance.mutateAsync();
      router.push(routes.project(projectId).storyboard);
    } catch (error) {
      setPageError(error);
    } finally {
      setIsContinuing(false);
    }
  }

  async function handleAdd(body: SceneCreate) {
    const result = await addScene.mutateAsync(body);
    addInvalidations(result.invalidations);
  }

  const failedScriptJob = scriptJob.data?.status === "failed" ? scriptJob.data : null;

  function editorProps(scene: SceneRead, index: number) {
    return {
      projectId,
      scene,
      sceneNumber: index + 1,
      cast: project.cast,
      hasAudioTags: project.tts_provider === "elevenlabs",
      isLocked,
      isApproving: approvingIds.has(scene.id) || approveAll.isPending,
      isDeleting: deleteScene.isPending && deleteScene.variables === scene.id,
      isReordering: reorderScene.isPending,
      canMoveUp: index > 0,
      canMoveDown: index < scenes.length - 1,
      canMergeNext: index < scenes.length - 1,
      error: sceneErrors[scene.id] ?? null,
      onApprove: () => handleApprove(scene.id),
      onMoveUp: () => handleReorder(scene, index - 1),
      onMoveDown: () => handleReorder(scene, index + 1),
      onDelete: () =>
        deleteScene.mutate(scene.id, {
          onSuccess: () =>
            showToast({
              id: "episode-script-stage-notice",
              tone: "info",
              message: messages.script.sceneDeleted,
              duration: 0,
            }),
          onError: (error) => setPageError(error),
        }),
      onInvalidations: addInvalidations,
      onDirtyChange: handleDirtyChange,
    };
  }

  const regenerateButton = !isFrozen && canRegenerateEpisodeScript(scenes) && (
    <Button
      size={isWide ? "sm" : "md"}
      onClick={() => setIsConfirmingRegenerate(true)}
      disabled={isLocked}
    >
      {messages.script.regenerate}
    </Button>
  );
  usePageCommands(
    !isFrozen && !isLocked && canApproveAll && !hasUnsavedChanges && !approveAll.isPending
      ? [
          {
            id: "approve-all-scripts",
            group: "actions",
            label: messages.script.approveAll,
            icon: "check",
            run: () => approveAll.mutate(undefined, { onError: (error) => setPageError(error) }),
          },
        ]
      : [],
  );
  const approveAllButton = !isFrozen && (
    <Button
      size={isWide ? "sm" : "md"}
      variant={isWide ? "secondary" : "primary"}
      onClick={() => approveAll.mutate(undefined, { onError: (error) => setPageError(error) })}
      isLoading={approveAll.isPending}
      disabled={isLocked || !canApproveAll || hasUnsavedChanges}
    >
      {approveAll.isPending ? messages.script.approvingAll : messages.script.approveAll}
    </Button>
  );
  const notices = (
    <>
      {project.stage !== "script" && !isFrozen && (
        <PastStageNotice
          projectId={project.id}
          text={messages.script.pastStage(messages.stage[project.stage])}
        />
      )}
      {isGenerating && (
        <Alert tone="info" title={messages.script.generatingTitle}>
          <span className="flex items-center gap-2">
            <Spinner />
            {messages.script.generatingBody}
          </span>
        </Alert>
      )}
      {failedScriptJob && (
        <Alert tone="error" onDismiss={() => setScriptJobId(null)}>
          {messages.script.jobFailed(failedScriptJob.error_message)}
          <LimitHint errorMessage={failedScriptJob.error_message} />
        </Alert>
      )}
      {pageError !== null && <ErrorAlert error={pageError} onDismiss={() => setPageError(null)} />}
      <InvalidationNotice invalidations={invalidations} onDismiss={() => setInvalidations([])} />
    </>
  );
  const assistant = scenes.length > 0 && (
    <>
      <StoryOutline projectId={project.id} />
      <ScriptAssistant
        scenes={scenes}
        isEpisode
        targetSeconds={
          project.target_duration_seconds ?? series.data?.target_episode_duration_seconds ?? null
        }
      />
    </>
  );
  const castManager = <CastManager project={project} isLocked={isLocked} />;
  const addSceneForm = !isGenerating && !isFrozen && (
    <AddSceneForm
      isEpisode
      isAdding={addScene.isPending}
      isDisabled={isLocked}
      error={addScene.error}
      onAdd={handleAdd}
    />
  );
  const dialogs = (
    <ConfirmDialog
      isOpen={isConfirmingRegenerate}
      title={messages.script.regenerateTitle}
      confirmLabel={messages.script.regenerate}
      onConfirm={handleGenerate}
      onCancel={() => setIsConfirmingRegenerate(false)}
    >
      {messages.script.regenerateBody}
    </ConfirmDialog>
  );

  if (isWide && scenes.length > 0) {
    const toolbar = (
      <>
        <p className="min-w-0 flex-1 truncate text-xs text-muted">{messages.episodeScript.intro}</p>
        {regenerateButton}
        {project.stage === "script" && (
          <WorkspaceContinueButton
            label={messages.script.continue}
            busyLabel={messages.script.continuing}
            isAllApproved={approvedCount === scenes.length}
            isContinuing={isContinuing}
            isDisabled={isLocked || hasUnsavedChanges}
            onContinue={() => void handleContinue()}
          />
        )}
      </>
    );
    return (
      <>
        <StageWorkspace
          project={project}
          timeline="summary"
          tones={scenes.map(scriptTone)}
          noneLabel={messages.status.draft}
          row={(scene) => ({
            text: scene.lines[0]?.text ?? "",
            meta: <RowMeta label={messages.workspace.lineCount(scene.lines.length)} />,
          })}
          sceneActions={approveAllButton}
          actionsLabel={messages.workspace.actions.script}
          activeJobCount={activeJobs.length}
          keysHint={messages.workspace.keysHints.script}
          keepScenesMounted
          renderScene={(args) => (
            <EpisodeSceneEditor
              key={args.scene.id}
              {...editorProps(args.scene, args.index)}
              workspace={{
                args,
                toolbar,
                notices,
                sceneTabExtra: (
                  <>
                    {addSceneForm}
                    {castManager}
                  </>
                ),
                assistant,
              }}
            />
          )}
        />
        {dialogs}
      </>
    );
  }

  return (
    <CardPage isWide={isWide} project={project} activeJobs={activeJobs}>
      <div className="flex flex-col gap-6 pb-28">
        <StageHeader
          title={messages.script.heading}
          intro={messages.episodeScript.intro}
          actions={
            scenes.length > 0 &&
            !isFrozen && (
              <>
                {regenerateButton}
                {approveAllButton}
              </>
            )
          }
        />

        {notices}
        {assistant}
        {castManager}

        {scenes.length === 0 ? (
          !isGenerating && (
            <StageEmptyState
              title={messages.script.emptyTitle}
              body={messages.episodeScript.emptyBody}
              action={
                <ScriptSourcePicker
                  canKeepWording={false}
                  isStarting={generateScript.isPending}
                  isDisabled={isFrozen}
                  onGenerate={handleGenerate}
                />
              }
            />
          )
        ) : (
          <ol className="flex flex-col gap-4">
            {scenes.map((scene, index) => (
              <li key={scene.id}>
                <EpisodeSceneEditor {...editorProps(scene, index)} />
              </li>
            ))}
          </ol>
        )}

        {addSceneForm}

        {scenes.length > 0 && project.stage === "script" && (
          <ContinueBar
            approvedCount={approvedCount}
            totalCount={scenes.length}
            label={messages.script.continue}
            busyLabel={messages.script.continuing}
            isContinuing={isContinuing}
            isDisabled={isLocked || hasUnsavedChanges}
            onContinue={() => void handleContinue()}
          />
        )}

        {dialogs}
      </div>
    </CardPage>
  );
}
