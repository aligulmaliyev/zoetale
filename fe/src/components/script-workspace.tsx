"use client";

import { useState, type ReactNode } from "react";

import {
  SceneScriptActions,
  SceneScriptFields,
  SceneScriptFooter,
  scriptSceneState,
  type SceneScriptEditorProps,
} from "@/components/scene-script-editor";
import {
  RowMeta,
  StageWorkspace,
  WorkspaceCentre,
  WorkspaceInspector,
  assetTone,
  useWorkspaceKeys,
  type WorkspaceSceneArgs,
  type WorkspaceTab,
} from "@/components/stage-workspace";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import type { ProjectRead, SceneRead } from "@/lib/api-client";

/** The parts of the Script page every scene shares, built once by the stage. */
export interface ScriptWorkspaceShared {
  project: ProjectRead;
  activeJobCount: number;
  /** Above the editor: regenerate the script, Continue. */
  toolbar: ReactNode;
  /** Alerts for the whole stage (script job, errors, invalidations). */
  notices: ReactNode;
  /** Under the scene list: approve every scene. */
  sceneActions: ReactNode;
  /** The Assistant tab: the script assistant (and, where offered, a new script). */
  assistant: ReactNode;
  /** In the Scene tab: add a scene. */
  addSceneForm: ReactNode;
  /** Next to the scene's Approve in the footer. */
  approveAll: ReactNode;
}

/** A narration scene's script text in a row: its words. */
function scriptRow(scene: SceneRead, messages: Messages) {
  const words = scene.narration.trim() === "" ? 0 : scene.narration.trim().split(/\s+/).length;
  return {
    text: scene.narration,
    meta: <RowMeta label={messages.workspace.wordCount(words)} />,
  };
}

/** The script of a scene's status as a tone (a script is never "none" or stale). */
export function scriptTone(scene: SceneRead) {
  return assetTone({ status: scene.script_status });
}

/**
 * The Script stage of a narration project on wide screens: the scene's narration and image
 * prompt in the middle; Scene (move, split at the caret, merge, delete, add), Rewrite, and
 * Assistant on the right; Save, Approve, and Approve all in reach. Keys: J / K scenes,
 * A approve, R opens Rewrite (a suggestion: nothing changes until it is applied).
 */
export function ScriptWorkspace({
  shared,
  editorProps,
  rewritePanel,
}: {
  shared: ScriptWorkspaceShared;
  editorProps: (scene: SceneRead, index: number) => SceneScriptEditorProps;
  rewritePanel: (scene: SceneRead) => ReactNode;
}) {
  const messages = useMessages();
  const { project } = shared;
  return (
    <StageWorkspace
      project={project}
      timeline="summary"
      tones={project.scenes.map(scriptTone)}
      noneLabel={messages.status.draft}
      row={(scene) => scriptRow(scene, messages)}
      sceneActions={shared.sceneActions}
      actionsLabel={messages.workspace.actions.script}
      activeJobCount={shared.activeJobCount}
      keysHint={messages.workspace.keysHints.script}
      renderScene={(args) => (
        <NarrationScriptScene
          key={args.scene.id}
          args={args}
          shared={shared}
          editor={editorProps(args.scene, args.index)}
          rewritePanel={rewritePanel(args.scene)}
        />
      )}
    />
  );
}

function NarrationScriptScene({
  args,
  shared,
  editor,
  rewritePanel,
}: {
  args: WorkspaceSceneArgs;
  shared: ScriptWorkspaceShared;
  editor: SceneScriptEditorProps;
  rewritePanel: ReactNode;
}) {
  const messages = useMessages();
  const [caret, setCaret] = useState<number | null>(null);
  const { canApprove, isBusy } = scriptSceneState(editor, caret);
  const heading = messages.scene.heading(editor.sceneNumber);

  useWorkspaceKeys({
    isActive: args.isSelected,
    onMove: args.selectOffset,
    onApprove: () => {
      if (canApprove && !isBusy && !editor.isApproving) {
        editor.onApprove();
      }
    },
    onRegenerate: () => args.onTabChange("rewrite"),
  });

  return (
    <>
      <WorkspaceCentre
        heading={heading}
        toolbar={shared.toolbar}
        notices={shared.notices}
        lanes={args.lanes}
      >
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
          <SceneEditState isDirty={editor.isDirty} isSaving={editor.isSaving} />
          <SceneScriptFields editor={editor} onCaretChange={setCaret} layout="workspace" />
          {editor.characters}
          {editor.error !== null && editor.error !== undefined && (
            <ErrorAlert error={editor.error} />
          )}
        </div>
      </WorkspaceCentre>
      <WorkspaceInspector
        title={heading}
        status={<StatusBadge status={editor.scene.script_status} />}
        tab={args.tab}
        onTabChange={args.onTabChange}
        tabs={scriptTabs(messages, {
          scene: (
            <>
              <SceneScriptActions editor={editor} caret={caret} variant="menu" />
              <p className="text-xs text-muted">{messages.workspace.splitAtCaret}</p>
              {shared.addSceneForm}
            </>
          ),
          rewrite: rewritePanel,
          assistant: shared.assistant,
        })}
        footer={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {shared.approveAll}
            <SceneScriptFooter editor={editor} caret={caret} />
          </div>
        }
      />
    </>
  );
}

/** "Unsaved changes" / "Saving…" over a scene's text. */
export function SceneEditState({ isDirty, isSaving }: { isDirty: boolean; isSaving: boolean }) {
  const messages = useMessages();
  if (!isDirty && !isSaving) {
    return null;
  }
  return (
    <p className="flex items-center gap-2 text-xs">
      {isDirty && <span className="font-medium text-accent-strong">{messages.scene.unsaved}</span>}
      {isSaving && (
        <span role="status" className="text-muted">
          {messages.common.saving}
        </span>
      )}
    </p>
  );
}

/** The Script inspector's tabs: Scene, Rewrite, Assistant. */
export function scriptTabs(
  messages: Messages,
  content: { scene: ReactNode; rewrite: ReactNode; assistant: ReactNode },
): WorkspaceTab[] {
  return [
    { id: "scene", label: messages.workspace.tabs.scene, content: content.scene },
    {
      id: "rewrite",
      label: messages.workspace.tabs.rewrite,
      content: content.rewrite ?? (
        <p className="text-xs text-muted">{messages.workspace.rewriteNeedsText}</p>
      ),
    },
    { id: "assistant", label: messages.workspace.tabs.assistant, content: content.assistant },
  ];
}
