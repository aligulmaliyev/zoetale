"use client";

import { useCallback, useEffect, useId, useState, type FormEvent, type ReactNode } from "react";

import { CharacterToggles } from "@/components/character-chips";
import { DialogueLineEditor } from "@/components/dialogue-line-editor";
import { SceneRewritePanel } from "@/components/scene-rewrite-panel";
import {
  SceneActionButton,
  SceneActionsMenu,
  SvgIcon,
  TEXTAREA_CLASSES,
} from "@/components/scene-script-editor";
import { SceneEditState, scriptTabs } from "@/components/script-workspace";
import {
  WorkspaceCentre,
  WorkspaceInspector,
  useWorkspaceKeys,
  type WorkspaceSceneArgs,
} from "@/components/stage-workspace";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon } from "@/components/ui/icon";
import {
  useAddLine,
  useDeleteLine,
  useSetSceneCharacters,
  useUpdateLine,
} from "@/hooks/use-episode";
import { useMergeNextScene, useSaveScene, useSplitScene } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, InvalidationRead, LineCreate, SceneRead } from "@/lib/api-client";
import { MAX_LINES_PER_SCENE } from "@/lib/dialogue";

/** What the episode's Script workspace shares with every scene. */
export interface EpisodeScriptWorkspace {
  args: WorkspaceSceneArgs;
  toolbar: ReactNode;
  notices: ReactNode;
  /** The Scene tab under the scene's own actions: add a scene, the cast. */
  sceneTabExtra: ReactNode;
  assistant: ReactNode;
}

interface EpisodeSceneEditorProps {
  projectId: string;
  scene: SceneRead;
  sceneNumber: number;
  cast: CharacterRead[];
  /** Editing is blocked (script job running, render generating, completed episode). */
  isLocked: boolean;
  isApproving: boolean;
  isDeleting: boolean;
  isReordering: boolean;
  canMoveUp: boolean;
  canMoveDown: boolean;
  error: unknown;
  onApprove: () => void;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onDelete: () => void;
  onInvalidations: (invalidations: InvalidationRead[]) => void;
  onDirtyChange: (sceneId: string, isDirty: boolean) => void;
  /** The next scene can be joined into this one (false for the last scene). */
  canMergeNext?: boolean;
  /** M28: the series speaks with ElevenLabs; lines get delivery tags. */
  hasAudioTags?: boolean;
  /** Wide screens: the scene as the workspace's centre and inspector instead of a card. */
  workspace?: EpisodeScriptWorkspace;
}

/** A cartoon scene on the Script page: image prompt, characters shown, and dialogue lines. */
export function EpisodeSceneEditor({
  projectId,
  scene,
  sceneNumber,
  cast,
  isLocked,
  isApproving,
  isDeleting,
  isReordering,
  canMoveUp,
  canMoveDown,
  error,
  onApprove,
  onMoveUp,
  onMoveDown,
  onDelete,
  onInvalidations,
  onDirtyChange,
  canMergeNext = false,
  hasAudioTags = false,
  workspace,
}: EpisodeSceneEditorProps) {
  const messages = useMessages();
  const headingId = useId();
  const promptId = useId();
  const [prompt, setPrompt] = useState<string | null>(null);
  const [dirtyLineIds, setDirtyLineIds] = useState<ReadonlySet<string>>(new Set());
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);
  const [localError, setLocalError] = useState<unknown>(null);
  const saveScene = useSaveScene(projectId);
  const setCharacters = useSetSceneCharacters(projectId);
  const addLine = useAddLine(projectId);
  const updateLine = useUpdateLine(projectId);
  const deleteLine = useDeleteLine(projectId);
  const splitScene = useSplitScene(projectId);
  const mergeNextScene = useMergeNextScene(projectId);
  const [isConfirmingMerge, setIsConfirmingMerge] = useState(false);
  const [isSavingPrompt, setIsSavingPrompt] = useState(false);

  const isPromptDirty = prompt !== null && prompt.trim() !== scene.image_prompt;
  const hasDirtyLines = dirtyLineIds.size > 0;
  const isDirty = isPromptDirty || hasDirtyLines || isSavingPrompt;
  const isBusy = isLocked || isDeleting;
  const canApprove =
    scene.script_status === "pending_approval" && scene.lines.length > 0 && !isDirty;
  const needsAttention = isDirty || scene.script_status === "pending_approval";

  useEffect(() => {
    onDirtyChange(scene.id, isDirty);
  }, [scene.id, isDirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange(scene.id, false), [scene.id, onDirtyChange]);

  useWorkspaceKeys({
    isActive: workspace?.args.isSelected ?? false,
    onMove: (offset) => workspace?.args.selectOffset(offset),
    onApprove: () => {
      if (canApprove && !isBusy && !isApproving) {
        onApprove();
      }
    },
    onRegenerate: () => workspace?.args.onTabChange("rewrite"),
  });

  const handleLineDirty = useCallback((lineId: string, isLineDirty: boolean) => {
    setDirtyLineIds((ids) => {
      if (ids.has(lineId) === isLineDirty) {
        return ids;
      }
      const next = new Set(ids);
      if (isLineDirty) {
        next.add(lineId);
      } else {
        next.delete(lineId);
      }
      return next;
    });
  }, []);

  async function handleSavePrompt() {
    if (!isPromptDirty || prompt === null) {
      setPrompt(null);
      return;
    }
    if (prompt.trim() === "") {
      setLocalError(new Error(messages.scene.emptyField(messages.scene.imagePrompt)));
      return;
    }
    setIsSavingPrompt(true);
    setLocalError(null);
    try {
      const result = await saveScene(scene.id, { image_prompt: prompt.trim() });
      onInvalidations(result.invalidations);
      setPrompt(null);
    } catch (saveError) {
      setLocalError(saveError);
    } finally {
      setIsSavingPrompt(false);
    }
  }

  function run<T>(promise: Promise<T>, onDone?: (value: T) => void) {
    setLocalError(null);
    promise.then(onDone).catch((mutationError: unknown) => setLocalError(mutationError));
  }

  const approveHint =
    scene.lines.length === 0
      ? messages.episodeScript.approveNeedsLines
      : isDirty
        ? messages.episodeScript.approveNeedsSave
        : null;

  const shotBadge = scene.shot && (
    <span title={messages.scene.shotHint}>
      <Badge tone="neutral">
        {messages.scene.shots[scene.shot]}
        {scene.has_dialogue_on_screen && ` · ${messages.scene.dialogueOnScreen}`}
      </Badge>
    </span>
  );

  function actions(variant: "icons" | "list") {
    return (
      <>
        <SceneActionButton
          variant={variant}
          label={messages.scene.moveUp(sceneNumber)}
          onClick={onMoveUp}
          disabled={isBusy || isReordering || !canMoveUp}
          icon={<SvgIcon path="M10 4l-6 6h4v6h4v-6h4z" />}
        />
        <SceneActionButton
          variant={variant}
          label={messages.scene.moveDown(sceneNumber)}
          onClick={onMoveDown}
          disabled={isBusy || isReordering || !canMoveDown}
          icon={<SvgIcon path="M10 16l6-6h-4V4H8v6H4z" />}
        />
        {canMergeNext && (
          <SceneActionButton
            variant={variant}
            label={messages.scene.mergeNext(sceneNumber)}
            onClick={() => setIsConfirmingMerge(true)}
            disabled={isBusy || isReordering || isDirty || mergeNextScene.isPending}
            icon={<Icon name="layers" className="size-4" />}
          />
        )}
        <SceneActionButton
          variant={variant}
          label={messages.scene.delete(sceneNumber)}
          onClick={() => setIsConfirmingDelete(true)}
          disabled={isBusy}
          isDanger
          icon={<SvgIcon path="M7 3h6l1 2h3v2H3V5h3l1-2zm-2 6h10l-1 8H6L5 9z" />}
        />
      </>
    );
  }

  const promptField = (
    <div className="flex flex-col gap-2">
      <label htmlFor={promptId} className="text-sm font-medium">
        {messages.scene.imagePrompt}
      </label>
      <textarea
        id={promptId}
        value={prompt ?? scene.image_prompt}
        onChange={(event) => setPrompt(event.target.value)}
        onBlur={() => void handleSavePrompt()}
        disabled={isBusy}
        rows={2}
        className={`${TEXTAREA_CLASSES} min-h-16 text-muted-strong`}
      />
    </div>
  );

  const charactersField = (
    <div className="flex flex-col gap-2">
      <p className="text-sm font-medium">{messages.episodeScript.sceneCharacters}</p>
      <p className="text-xs text-muted">{messages.episodeScript.sceneCharactersHint}</p>
      <CharacterToggles
        cast={cast}
        selectedIds={scene.character_ids}
        isDisabled={isBusy || setCharacters.isPending}
        onChange={(characterIds) =>
          run(setCharacters.mutateAsync({ sceneId: scene.id, characterIds }), (result) =>
            onInvalidations(result.invalidations),
          )
        }
      />
    </div>
  );

  const lineList =
    scene.lines.length === 0 ? (
      <p className="text-sm text-muted">{messages.episodeScript.noLines}</p>
    ) : (
      <ol className="flex flex-col gap-2">
        {scene.lines.map((line, index) => (
          <li key={line.id}>
            <DialogueLineEditor
              line={line}
              lineNumber={index + 1}
              cast={cast}
              hasAudioTags={hasAudioTags}
              isDisabled={isBusy || updateLine.isPending || deleteLine.isPending}
              canMoveUp={index > 0}
              canMoveDown={index < scene.lines.length - 1}
              onSave={async (changes) => {
                const result = await updateLine.mutateAsync({ lineId: line.id, changes });
                onInvalidations(result.invalidations);
              }}
              onMove={(position) =>
                run(updateLine.mutateAsync({ lineId: line.id, changes: { position } }), (result) =>
                  onInvalidations(result.invalidations),
                )
              }
              onDelete={() => run(deleteLine.mutateAsync(line.id))}
              onDirtyChange={handleLineDirty}
            />
            {index < scene.lines.length - 1 && (
              <button
                type="button"
                onClick={() =>
                  run(splitScene.mutateAsync({ sceneId: scene.id, at: index + 1 }), (result) =>
                    onInvalidations(result.invalidations),
                  )
                }
                disabled={isBusy || hasDirtyLines || splitScene.isPending}
                className="mt-1 ml-1 inline-flex items-center gap-2 rounded-control px-1 text-xs text-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-40"
              >
                <Icon name="scissors" className="size-3.5" />
                {messages.line.splitAfter(index + 1)}
              </button>
            )}
          </li>
        ))}
      </ol>
    );

  const rewritePanel = scene.lines.length > 0 && (
    <SceneRewritePanel
      scene={scene}
      cast={cast}
      isDisabled={isBusy || isDirty}
      onApply={async (suggestion) => {
        setLocalError(null);
        try {
          for (const [index, line] of scene.lines.entries()) {
            const next = suggestion.lines[index]?.trim();
            if (next && next !== line.text) {
              const result = await updateLine.mutateAsync({
                lineId: line.id,
                changes: { text: next },
              });
              onInvalidations(result.invalidations);
            }
          }
          if (suggestion.image_prompt.trim() !== scene.image_prompt.trim()) {
            const result = await saveScene(scene.id, {
              image_prompt: suggestion.image_prompt.trim(),
            });
            onInvalidations(result.invalidations);
          }
        } catch (applyError) {
          setLocalError(applyError);
          throw applyError;
        }
      }}
    />
  );

  const addLineForm =
    scene.lines.length < MAX_LINES_PER_SCENE ? (
      <AddLineForm
        cast={cast}
        defaultSpeakerId={scene.character_ids[0] ?? null}
        isDisabled={isBusy}
        isAdding={addLine.isPending}
        onAdd={async (body) => {
          setLocalError(null);
          try {
            const result = await addLine.mutateAsync({ sceneId: scene.id, body });
            onInvalidations(result.invalidations);
            return true;
          } catch (addError) {
            setLocalError(addError);
            return false;
          }
        }}
      />
    ) : (
      <p className="text-xs text-muted">{messages.episodeScript.lineLimit(MAX_LINES_PER_SCENE)}</p>
    );

  const shownError = localError ?? error;
  const errorAlert = shownError !== null && shownError !== undefined && (
    <ErrorAlert error={shownError} onDismiss={() => setLocalError(null)} />
  );

  const approveFooter = (
    <>
      {scene.script_status === "pending_approval" && approveHint && (
        <span className="text-xs text-muted">{approveHint}</span>
      )}
      <Button
        size="sm"
        variant="accent"
        onClick={onApprove}
        data-shortcut="approve"
        isLoading={isApproving}
        disabled={isBusy || !canApprove}
      >
        {isApproving ? messages.scene.approving : messages.scene.approve}
      </Button>
    </>
  );

  const dialogs = (
    <>
      <ConfirmDialog
        isOpen={isConfirmingDelete}
        title={messages.scene.deleteTitle}
        confirmLabel={messages.common.delete}
        isConfirming={isDeleting}
        onConfirm={() => {
          setIsConfirmingDelete(false);
          onDelete();
        }}
        onCancel={() => setIsConfirmingDelete(false)}
      >
        {messages.scene.deleteBody}
      </ConfirmDialog>
      <ConfirmDialog
        isOpen={isConfirmingMerge}
        title={messages.scene.mergeTitle}
        confirmLabel={messages.scene.mergeConfirm}
        onConfirm={() => {
          setIsConfirmingMerge(false);
          run(mergeNextScene.mutateAsync(scene.id), (result) =>
            onInvalidations(result.invalidations),
          );
        }}
        onCancel={() => setIsConfirmingMerge(false)}
      >
        {messages.episodeScript.mergeBody}
      </ConfirmDialog>
    </>
  );

  if (workspace) {
    const heading = messages.scene.heading(sceneNumber);
    return (
      <>
        <WorkspaceCentre
          heading={heading}
          toolbar={workspace.toolbar}
          notices={workspace.notices}
          lanes={workspace.args.lanes}
        >
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
            <SceneEditState isDirty={isDirty} isSaving={isSavingPrompt} />
            <div className="flex flex-col gap-2">
              <p className="text-sm font-medium">{messages.episodeScript.lines}</p>
              {lineList}
              {addLineForm}
            </div>
            {charactersField}
            {promptField}
            {errorAlert}
          </div>
        </WorkspaceCentre>
        <WorkspaceInspector
          title={heading}
          subtitle={shotBadge}
          status={<StatusBadge status={scene.script_status} />}
          tab={workspace.args.tab}
          onTabChange={workspace.args.onTabChange}
          tabs={scriptTabs(messages, {
            scene: (
              <>
                <SceneActionsMenu>{actions("list")}</SceneActionsMenu>
                {workspace.sceneTabExtra}
              </>
            ),
            rewrite: rewritePanel || null,
            assistant: workspace.assistant,
          })}
          footer={
            <div className="flex flex-wrap items-center justify-end gap-2">{approveFooter}</div>
          }
        />
        {dialogs}
      </>
    );
  }

  return (
    <section
      id={`script-scene-${scene.id}`}
      className={`border-y border-l-4 border-l-transparent py-4 pl-3 sm:py-5 sm:pl-4 ${
        needsAttention ? "border-l-accent" : ""
      }`}
    >
      <article
        aria-labelledby={headingId}
        data-scene-card=""
        tabIndex={-1}
        className="rounded-card focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus flex flex-col gap-4"
      >
        <header className="flex flex-wrap items-center gap-2">
          <h3 id={headingId} className="text-base font-semibold">
            {messages.scene.heading(sceneNumber)}
          </h3>
          <StatusBadge status={scene.script_status} />
          {shotBadge}
          <div className="ml-auto flex items-center gap-1">{actions("icons")}</div>
        </header>

        {promptField}
        {charactersField}

        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium">{messages.episodeScript.lines}</p>
          {lineList}
          {rewritePanel}
          {addLineForm}
        </div>

        {errorAlert}

        <footer className="flex flex-wrap items-center justify-end gap-2">{approveFooter}</footer>
      </article>
      {dialogs}
    </section>
  );
}

interface AddLineFormProps {
  cast: CharacterRead[];
  defaultSpeakerId: string | null;
  isDisabled: boolean;
  isAdding: boolean;
  onAdd: (body: LineCreate) => Promise<boolean>;
}

/** A new line at the end of the scene: speaker and text. */
function AddLineForm({ cast, defaultSpeakerId, isDisabled, isAdding, onAdd }: AddLineFormProps) {
  const messages = useMessages();
  const id = useId();
  const [speaker, setSpeaker] = useState<string | null>(null);
  const [text, setText] = useState("");
  const speakerValue = speaker ?? defaultSpeakerId ?? "";

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (text.trim() === "") {
      return;
    }
    const isAdded = await onAdd({
      character_id: speakerValue === "" ? null : speakerValue,
      text: text.trim(),
      style: "",
      audio_tags: [],
    });
    if (isAdded) {
      setText("");
    }
  }

  return (
    <form
      onSubmit={(event) => void handleSubmit(event)}
      className="flex flex-col gap-2 rounded-control border border-border border-dashed p-2 sm:flex-row sm:items-center"
    >
      <label htmlFor={`${id}-speaker`} className="sr-only">
        {messages.episodeScript.newLineSpeaker}
      </label>
      <select
        id={`${id}-speaker`}
        value={speakerValue}
        onChange={(event) => setSpeaker(event.target.value)}
        disabled={isDisabled || isAdding}
        className="h-9 rounded-control border border-border bg-surface px-2 text-sm text-foreground focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 sm:w-40"
      >
        <option value="">{messages.character.narrator}</option>
        {cast.map((character) => (
          <option key={character.id} value={character.id}>
            {character.name}
          </option>
        ))}
      </select>
      <label htmlFor={`${id}-text`} className="sr-only">
        {messages.episodeScript.newLineText}
      </label>
      <input
        id={`${id}-text`}
        value={text}
        onChange={(event) => setText(event.target.value)}
        disabled={isDisabled || isAdding}
        maxLength={1000}
        placeholder={messages.episodeScript.newLinePlaceholder}
        className="h-9 min-w-0 flex-1 rounded-control border border-border bg-surface px-3 text-sm text-foreground placeholder:text-muted focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40"
      />
      <Button
        type="submit"
        size="sm"
        isLoading={isAdding}
        disabled={isDisabled || text.trim() === ""}
        className="shrink-0"
      >
        {isAdding ? messages.episodeScript.addingLine : messages.episodeScript.addLine}
      </Button>
    </form>
  );
}
