"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { AddSceneForm } from "@/components/add-scene-form";
import { EpisodeScriptEditor } from "@/components/episode-script-stage";
import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { LimitHint } from "@/components/limit-hint";
import { SceneScriptEditor, type SceneScriptEditorProps } from "@/components/scene-script-editor";
import { SceneRewritePanel } from "@/components/scene-rewrite-panel";
import { ScriptAssistant } from "@/components/script-assistant";
import { NarrationCastPanel, NarrationSceneCharacters } from "@/components/narration-cast";
import { RecurringSubjects } from "@/components/recurring-subjects";
import { StoryOutline } from "@/components/story-outline";
import { ScriptWorkspace } from "@/components/script-workspace";
import {
  ContinueBar,
  StageEmptyState,
  StageHeader,
  StageLoadError,
  PastStageNotice,
} from "@/components/stage-layout";
import { CardPage } from "@/components/stage-card-page";
import { ScriptSourcePicker } from "@/components/script-source-picker";
import { WORKSPACE_MEDIA_QUERY, WorkspaceContinueButton } from "@/components/stage-workspace";
import { useReportUnsavedChanges } from "@/components/unsaved-changes";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useJob, useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands } from "@/hooks/use-page-commands";
import {
  latestProjectAfterApprovals,
  useAddScene,
  useAdvanceProject,
  useApproveAllScenes,
  useApproveScene,
  useDeleteScene,
  useGenerateScript,
  useMergeNextScene,
  useProject,
  useReorderScene,
  useSaveScene,
  useSplitScene,
} from "@/hooks/use-project";
import { useSceneDrafts } from "@/hooks/use-scene-drafts";
import { useMessages } from "@/i18n/locale-provider";
import type {
  ScriptGenerate,
  InvalidationRead,
  ProjectRead,
  SceneCreate,
  SceneRead,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { routes } from "@/lib/routes";

/** Regenerating replaces every scene, so it is offered only while nothing depends on them. */
function canRegenerateScript(scenes: SceneRead[]) {
  return scenes.every(
    (scene) =>
      scene.script_status !== "approved" &&
      scene.current_image === null &&
      scene.current_audio === null,
  );
}

export function ScriptStage({ projectId }: { projectId: string }) {
  const { data: project, isPending, error: loadError, refetch } = useProject(projectId);

  if (isPending) {
    return <SceneSkeletons />;
  }
  if (loadError) {
    return <StageLoadError error={loadError} onRetry={() => void refetch()} />;
  }
  return project.format === "cartoon" ? (
    <EpisodeScriptEditor project={project} />
  ) : (
    <ScriptEditor project={project} />
  );
}

function ScriptEditor({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const projectId = project.id;
  const scenes = project.scenes;
  const queryClient = useQueryClient();
  const router = useRouter();
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);

  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const { dismissToast, showToast } = useToast();
  const [pageError, setPageError] = useState<unknown>(null);
  const [sceneErrors, setSceneErrors] = useState<Record<string, unknown>>({});
  const [approvingIds, setApprovingIds] = useState<ReadonlySet<string>>(new Set());
  const [isApprovingAll, setIsApprovingAll] = useState(false);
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
  const splitScene = useSplitScene(projectId);
  const mergeNextScene = useMergeNextScene(projectId);
  const deleteScene = useDeleteScene(projectId);
  const saveScene = useSaveScene(projectId);

  const drafts = useSceneDrafts({
    scenes,
    saveScene: async (sceneId, changes) => {
      const result = await saveScene(sceneId, changes);
      setInvalidations((current) => mergeInvalidations(current, result.invalidations));
    },
  });
  useReportUnsavedChanges(drafts.hasUnsavedChanges);

  const isGenerating =
    generateScript.isPending || activeJobs.some((job) => job.job_type === "generate_script");
  const approvedCount = scenes.filter((scene) => scene.script_status === "approved").length;
  const hasSomethingToApprove = scenes.some(
    (scene) => scene.script_status !== "approved" || drafts.isDirty(scene.id),
  );

  function setSceneError(sceneId: string, error: unknown) {
    setSceneErrors((errors) => ({ ...errors, [sceneId]: error }));
  }

  function setApproving(sceneId: string, isApproving: boolean) {
    setApprovingIds((ids) => {
      const next = new Set(ids);
      if (isApproving) {
        next.add(sceneId);
      } else {
        next.delete(sceneId);
      }
      return next;
    });
  }

  function scenesInCache() {
    return queryClient.getQueryData<ProjectRead>(queryKeys.project(projectId))?.scenes ?? [];
  }

  function isApprovedInCache(sceneId: string) {
    return scenesInCache().find((scene) => scene.id === sceneId)?.script_status === "approved";
  }

  async function handleApprove(sceneId: string) {
    setApproving(sceneId, true);
    setSceneError(sceneId, null);
    try {
      // Unsaved or in-flight text is saved first, so approval never applies to old text.
      await drafts.save(sceneId);
    } catch {
      setApproving(sceneId, false);
      return;
    }
    try {
      // An image-prompt-only edit keeps an approved script approved: nothing left to approve.
      if (!isApprovedInCache(sceneId)) {
        await approveScene.mutateAsync(sceneId);
      }
    } catch (error) {
      setSceneError(sceneId, error);
    } finally {
      setApproving(sceneId, false);
    }
  }

  async function handleApproveAll() {
    setIsApprovingAll(true);
    setPageError(null);
    try {
      await drafts.flushAll();
      if (!scenesInCache().every((scene) => scene.script_status === "approved")) {
        await approveAll.mutateAsync();
      }
    } catch (error) {
      setPageError(error);
    } finally {
      setIsApprovingAll(false);
    }
  }

  async function handleContinue() {
    setIsContinuing(true);
    setPageError(null);
    dismissToast("script-stage-notice");
    try {
      await drafts.flushAll();
      // Saving a narration edit sends the scene back to review; check the latest data, not this render's.
      const latest = await latestProjectAfterApprovals(queryClient, projectId);
      const isStillApproved =
        latest?.scenes.every((scene) => scene.script_status === "approved") ?? false;
      if (!isStillApproved) {
        showToast({
          id: "script-stage-notice",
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

  function handleGenerate(source?: ScriptGenerate) {
    setIsConfirmingRegenerate(false);
    setPageError(null);
    setScriptJobId(null);
    generateScript.mutate(source, {
      onSuccess: (job) => setScriptJobId(job.id),
      onError: (error) => setPageError(error),
    });
  }

  function handleReorder(scene: SceneRead, position: number) {
    setPageError(null);
    reorderScene.mutate(
      { sceneId: scene.id, position },
      {
        onSuccess: (result) =>
          setInvalidations((current) => mergeInvalidations(current, result.invalidations)),
        onError: (error) => setPageError(error),
      },
    );
  }

  function handleDelete(scene: SceneRead) {
    setSceneError(scene.id, null);
    const stageBefore = project.stage;
    deleteScene.mutate(scene.id, {
      onSuccess: () => {
        const latest = queryClient.getQueryData<ProjectRead>(queryKeys.project(projectId));
        showToast({
          id: "script-stage-notice",
          tone: "info",
          message:
            latest && latest.stage !== stageBefore
              ? `${messages.script.sceneDeleted} ${messages.script.stageMovedBack(messages.stage[latest.stage])}`
              : messages.script.sceneDeleted,
          duration: 0,
        });
      },
      onError: (error) => setSceneError(scene.id, error),
    });
  }

  function handleSplit(scene: SceneRead, at: number) {
    setSceneError(scene.id, null);
    splitScene.mutate(
      { sceneId: scene.id, at },
      {
        onSuccess: (result) => {
          setInvalidations((current) => mergeInvalidations(current, result.invalidations));
          showToast({ tone: "success", message: messages.scene.splitDone, duration: 4000 });
        },
        onError: (error) => setSceneError(scene.id, error),
      },
    );
  }

  function handleMergeNext(scene: SceneRead) {
    setSceneError(scene.id, null);
    mergeNextScene.mutate(scene.id, {
      onSuccess: (result) => {
        setInvalidations((current) => mergeInvalidations(current, result.invalidations));
        showToast({ tone: "success", message: messages.scene.mergeDone, duration: 4000 });
      },
      onError: (error) => setSceneError(scene.id, error),
    });
  }

  async function handleAdd(body: SceneCreate) {
    const result = await addScene.mutateAsync(body);
    setInvalidations((current) => mergeInvalidations(current, result.invalidations));
  }

  const failedScriptJob = scriptJob.data?.status === "failed" ? scriptJob.data : null;

  function editorProps(scene: SceneRead, index: number): SceneScriptEditorProps {
    return {
      scene,
      sceneNumber: index + 1,
      narration: drafts.getValue(scene, "narration"),
      imagePrompt: drafts.getValue(scene, "image_prompt"),
      isDirty: drafts.isDirty(scene.id),
      isSaving: drafts.isSaving(scene.id),
      isApproving: approvingIds.has(scene.id) || isApprovingAll,
      isDeleting: deleteScene.isPending && deleteScene.variables === scene.id,
      isReordering: reorderScene.isPending,
      isLocked: isGenerating,
      canMoveUp: index > 0,
      canMoveDown: index < scenes.length - 1,
      error: drafts.getSaveError(scene.id) ?? sceneErrors[scene.id] ?? null,
      onChange: (field, value) => drafts.setField(scene, field, value),
      onSave: () => void drafts.save(scene.id).catch(() => undefined),
      onDiscard: () => drafts.discard(scene.id),
      onApprove: () => void handleApprove(scene.id),
      onMoveUp: () => handleReorder(scene, index - 1),
      onMoveDown: () => handleReorder(scene, index + 1),
      onDelete: () => handleDelete(scene),
      onSplit: (at) => handleSplit(scene, at),
      onMergeNext: index < scenes.length - 1 ? () => handleMergeNext(scene) : undefined,
      isSplittingOrMerging:
        (splitScene.isPending && splitScene.variables?.sceneId === scene.id) ||
        (mergeNextScene.isPending && mergeNextScene.variables === scene.id),
      characters: project.library_cast.length > 0 && (
        <NarrationSceneCharacters
          project={project}
          scene={scene}
          isDisabled={isGenerating}
          onInvalidations={(items) =>
            setInvalidations((current) => mergeInvalidations(current, items))
          }
        />
      ),
    };
  }

  function rewritePanelFor(scene: SceneRead) {
    return (
      <SceneRewritePanel
        scene={scene}
        isDisabled={isGenerating || drafts.isDirty(scene.id)}
        onApply={(suggestion) => {
          drafts.setField(scene, "narration", suggestion.narration);
          drafts.setField(scene, "image_prompt", suggestion.image_prompt);
        }}
      />
    );
  }

  const regenerateButton = canRegenerateScript(scenes) && (
    <Button
      size={isWide ? "sm" : "md"}
      onClick={() => setIsConfirmingRegenerate(true)}
      disabled={isGenerating || isApprovingAll}
    >
      {messages.script.regenerate}
    </Button>
  );
  usePageCommands(
    !isGenerating && hasSomethingToApprove && !isApprovingAll
      ? [
          {
            id: "approve-all-scripts",
            group: "actions",
            label: messages.script.approveAll,
            icon: "check",
            run: () => void handleApproveAll(),
          },
        ]
      : [],
  );
  const approveAllButton = (
    <Button
      size={isWide ? "sm" : "md"}
      variant={isWide ? "secondary" : "primary"}
      onClick={() => void handleApproveAll()}
      isLoading={isApprovingAll}
      disabled={isGenerating || !hasSomethingToApprove}
    >
      {isApprovingAll ? messages.script.approvingAll : messages.script.approveAll}
    </Button>
  );
  const notices = (
    <>
      {project.stage !== "script" && (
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
      <NarrationCastPanel
        project={project}
        isLocked={isGenerating}
        onInvalidations={(items) =>
          setInvalidations((current) => mergeInvalidations(current, items))
        }
      />
      <RecurringSubjects
        project={project}
        isDisabled={isGenerating}
        onInvalidations={(items) =>
          setInvalidations((current) => mergeInvalidations(current, items))
        }
      />
      <ScriptAssistant
        scenes={scenes}
        isEpisode={false}
        targetSeconds={project.target_duration_seconds}
      />
    </>
  );
  const addSceneForm = (scenes.length > 0 || !isGenerating) && (
    <AddSceneForm
      isAdding={addScene.isPending}
      isDisabled={isGenerating}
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
    return (
      <>
        <ScriptWorkspace
          shared={{
            project,
            activeJobCount: activeJobs.length,
            toolbar: (
              <>
                <p className="min-w-0 flex-1 truncate text-xs text-muted">
                  {messages.script.intro}
                </p>
                {regenerateButton}
                {project.stage === "script" && (
                  <WorkspaceContinueButton
                    label={messages.script.continue}
                    busyLabel={messages.script.continuing}
                    isAllApproved={approvedCount === scenes.length}
                    isContinuing={isContinuing}
                    isDisabled={isGenerating || isApprovingAll}
                    onContinue={() => void handleContinue()}
                  />
                )}
              </>
            ),
            notices,
            sceneActions: approveAllButton,
            assistant,
            addSceneForm,
            approveAll: null,
          }}
          editorProps={editorProps}
          rewritePanel={rewritePanelFor}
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
          intro={messages.script.intro}
          actions={
            scenes.length > 0 && (
              <>
                {regenerateButton}
                {approveAllButton}
              </>
            )
          }
        />

        {notices}
        {assistant}
        {/* M34: the cast can change before the first script (the writer places it). */}
        {scenes.length === 0 && (
          <NarrationCastPanel
            project={project}
            isLocked={isGenerating}
            onInvalidations={(items) =>
              setInvalidations((current) => mergeInvalidations(current, items))
            }
          />
        )}

        {scenes.length === 0 ? (
          isGenerating ? (
            <SceneSkeletons />
          ) : (
            <EmptyScript onGenerate={handleGenerate} isStarting={generateScript.isPending} />
          )
        ) : (
          <ol className="flex flex-col gap-4">
            {scenes.map((scene, index) => (
              <li key={scene.id}>
                <SceneScriptEditor
                  {...editorProps(scene, index)}
                  rewritePanel={rewritePanelFor(scene)}
                />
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
            isDisabled={isGenerating || isApprovingAll}
            onContinue={() => void handleContinue()}
          />
        )}

        {dialogs}
      </div>
    </CardPage>
  );
}

function EmptyScript({
  onGenerate,
  isStarting,
}: {
  onGenerate: (source?: ScriptGenerate) => void;
  isStarting: boolean;
}) {
  const messages = useMessages();
  return (
    <StageEmptyState
      title={messages.script.emptyTitle}
      body={messages.script.emptyBody}
      action={<ScriptSourcePicker canKeepWording isStarting={isStarting} onGenerate={onGenerate} />}
    />
  );
}

function SceneSkeletons() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-4">
      {[0, 1, 2].map((index) => (
        <Card key={index} className="flex animate-pulse flex-col gap-3 p-5">
          <div className="h-4 w-24 rounded-control bg-surface-subtle" />
          <div className="h-16 rounded-control bg-surface-subtle" />
          <div className="h-10 rounded-control bg-surface-subtle" />
        </Card>
      ))}
    </div>
  );
}
