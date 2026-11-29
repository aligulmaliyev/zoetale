"use client";

import { useEffect, useId, useRef, useState, type FocusEvent, type ReactNode } from "react";

import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon } from "@/components/ui/icon";
import type { SceneField } from "@/hooks/use-scene-drafts";
import { useMessages } from "@/i18n/locale-provider";
import type { SceneRead } from "@/lib/api-client";

/** Buttons marked with this attribute do not trigger save-on-blur (e.g. Discard). */
export const KEEP_DRAFT_ATTRIBUTE = "data-keeps-draft";

export const TEXTAREA_CLASSES =
  "field-sizing-content block w-full resize-y rounded-control border border-border bg-surface px-3 py-2 text-sm text-foreground shadow-low placeholder:text-muted focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed disabled:opacity-60";

export interface SceneScriptEditorProps {
  scene: SceneRead;
  sceneNumber: number;
  narration: string;
  imagePrompt: string;
  isDirty: boolean;
  isSaving: boolean;
  isApproving: boolean;
  isDeleting: boolean;
  /** A reorder request is in flight somewhere in the list. */
  isReordering: boolean;
  /** Editing is blocked, e.g. while a script job replaces every scene. */
  isLocked: boolean;
  canMoveUp: boolean;
  canMoveDown: boolean;
  error: unknown;
  onChange: (field: SceneField, value: string) => void;
  onSave: () => void;
  onDiscard: () => void;
  onApprove: () => void;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onDelete: () => void;
  /** Split the saved narration at a character offset into this scene and a new one. */
  onSplit?: (at: number) => void;
  /** Join the next scene into this one; absent for the last scene. */
  onMergeNext?: () => void;
  isSplittingOrMerging?: boolean;
  /** "Rewrite with AI", shown under the text fields. */
  rewritePanel?: ReactNode;
  /** M34: which library characters the scene's image shows (a project with a cast). */
  characters?: ReactNode;
}

/** Where the narration can be split: the caret, when text stays on both sides. */
export function splitPoint(narration: string, caret: number | null): number | null {
  return caret !== null &&
    narration.slice(0, caret).trim() !== "" &&
    narration.slice(caret).trim() !== ""
    ? caret
    : null;
}

/** What a narration scene's parts share: busy, approvable, splittable. */
export function scriptSceneState(props: SceneScriptEditorProps, caret: number | null) {
  const isBusy = props.isLocked || props.isDeleting || (props.isSplittingOrMerging ?? false);
  const splitAt = splitPoint(props.narration, caret);
  return {
    isBusy,
    splitAt,
    canSplit: props.onSplit !== undefined && !props.isDirty && splitAt !== null,
    canApprove: props.isDirty || props.scene.script_status === "pending_approval",
  };
}

export function SceneScriptEditor(props: SceneScriptEditorProps) {
  const { scene, sceneNumber, isDirty, isSaving, error, rewritePanel } = props;
  const messages = useMessages();
  const headingId = useId();
  const [caret, setCaret] = useState<number | null>(null);
  const needsAttention = isDirty || scene.script_status === "pending_approval";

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
          {isDirty && (
            <span className="text-xs font-medium text-accent-strong">{messages.scene.unsaved}</span>
          )}
          {isSaving && (
            <span role="status" className="text-xs text-muted">
              {messages.common.saving}
            </span>
          )}
          <div className="ml-auto flex items-center gap-1">
            <SceneScriptActions editor={props} caret={caret} variant="icons" />
          </div>
        </header>

        <SceneScriptFields editor={props} onCaretChange={setCaret} layout="card" />

        {props.characters}

        {rewritePanel}

        {error !== null && error !== undefined && <ErrorAlert error={error} />}

        <footer className="flex flex-wrap items-center justify-end gap-2">
          <SceneScriptFooter editor={props} caret={caret} />
        </footer>
      </article>
    </section>
  );
}

/** The narration and the image prompt; leaving a field saves it. */
export function SceneScriptFields({
  editor,
  onCaretChange,
  layout,
}: {
  editor: SceneScriptEditorProps;
  onCaretChange: (caret: number | null) => void;
  /** The card puts the fields side by side on wide screens; the workspace stacks them. */
  layout: "card" | "workspace";
}) {
  const { narration, imagePrompt, isDirty, onChange, onSave } = editor;
  const messages = useMessages();
  const narrationId = useId();
  const imagePromptId = useId();
  const { isBusy } = scriptSceneState(editor, null);

  function handleBlur(event: FocusEvent<HTMLTextAreaElement>) {
    const next = event.relatedTarget;
    if (next instanceof HTMLElement && next.closest(`[${KEEP_DRAFT_ATTRIBUTE}]`)) {
      return;
    }
    if (isDirty) {
      onSave();
    }
  }

  return (
    <div className={layout === "card" ? "grid gap-4 lg:grid-cols-2" : "flex flex-col gap-4"}>
      <div className="flex flex-col gap-2">
        <label htmlFor={narrationId} className="text-sm font-medium">
          {messages.scene.narration}
        </label>
        <textarea
          id={narrationId}
          value={narration}
          onChange={(event) => onChange("narration", event.target.value)}
          onSelect={(event) => onCaretChange(event.currentTarget.selectionStart)}
          onBlur={handleBlur}
          disabled={isBusy}
          rows={layout === "card" ? 3 : 6}
          className={`${TEXTAREA_CLASSES} ${layout === "card" ? "min-h-20" : "min-h-32 text-base leading-relaxed"}`}
        />
      </div>

      <div className="flex flex-col gap-2">
        <label htmlFor={imagePromptId} className="text-sm font-medium">
          {messages.scene.imagePrompt}
        </label>
        <textarea
          id={imagePromptId}
          value={imagePrompt}
          onChange={(event) => onChange("image_prompt", event.target.value)}
          onBlur={handleBlur}
          disabled={isBusy}
          rows={2}
          className={`${TEXTAREA_CLASSES} min-h-16 text-muted-strong`}
        />
      </div>
    </div>
  );
}

const MOVE_UP_PATH = "M10 4l-6 6h4v6h4v-6h4z";
const MOVE_DOWN_PATH = "M10 16l6-6h-4V4H8v6H4z";
const DELETE_PATH = "M7 3h6l1 2h3v2H3V5h3l1-2zm-2 6h10l-1 8H6L5 9z";

/** Move, split at the caret, merge with the next scene, delete (asks first). As icons in the
 * card's header, or as a labelled list in the workspace's Scene tab. */
export function SceneScriptActions({
  editor,
  caret,
  variant,
}: {
  editor: SceneScriptEditorProps;
  caret: number | null;
  variant: "icons" | "list" | "menu";
}) {
  const {
    sceneNumber,
    isDeleting,
    isReordering,
    isDirty,
    canMoveUp,
    canMoveDown,
    onMoveUp,
    onMoveDown,
    onDelete,
    onSplit,
    onMergeNext,
  } = editor;
  const messages = useMessages();
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);
  const [isConfirmingMerge, setIsConfirmingMerge] = useState(false);
  const { isBusy, splitAt, canSplit } = scriptSceneState(editor, caret);
  const buttonVariant = variant === "menu" ? "list" : variant;
  const buttons = (
    <>
      <SceneActionButton
        variant={buttonVariant}
        label={messages.scene.moveUp(sceneNumber)}
        onClick={onMoveUp}
        disabled={isBusy || isReordering || !canMoveUp}
        icon={<SvgIcon path={MOVE_UP_PATH} />}
      />
      <SceneActionButton
        variant={buttonVariant}
        label={messages.scene.moveDown(sceneNumber)}
        onClick={onMoveDown}
        disabled={isBusy || isReordering || !canMoveDown}
        icon={<SvgIcon path={MOVE_DOWN_PATH} />}
      />
      {onSplit && (
        <SceneActionButton
          variant={buttonVariant}
          label={canSplit ? messages.scene.split(sceneNumber) : messages.scene.splitHint}
          onClick={() => splitAt !== null && onSplit(splitAt)}
          disabled={isBusy || isReordering || !canSplit}
          keepsDraft
          icon={<Icon name="scissors" className="size-4" />}
        />
      )}
      {onMergeNext && (
        <SceneActionButton
          variant={buttonVariant}
          label={messages.scene.mergeNext(sceneNumber)}
          onClick={() => setIsConfirmingMerge(true)}
          disabled={isBusy || isReordering || isDirty}
          icon={<Icon name="layers" className="size-4" />}
        />
      )}
      <SceneActionButton
        variant={buttonVariant}
        label={messages.scene.delete(sceneNumber)}
        onClick={() => setIsConfirmingDelete(true)}
        disabled={isBusy}
        isDanger
        icon={<SvgIcon path={DELETE_PATH} />}
      />
    </>
  );

  return (
    <>
      {variant === "menu" ? <SceneActionsMenu>{buttons}</SceneActionsMenu> : buttons}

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
          onMergeNext?.();
        }}
        onCancel={() => setIsConfirmingMerge(false)}
      >
        {messages.scene.mergeBody}
      </ConfirmDialog>
    </>
  );
}

/** Discard and Save while the text is changed, then Approve. */
export function SceneScriptFooter({
  editor,
  caret,
}: {
  editor: SceneScriptEditorProps;
  caret: number | null;
}) {
  const { isDirty, isSaving, isApproving, onDiscard, onSave, onApprove } = editor;
  const messages = useMessages();
  const { isBusy, canApprove } = scriptSceneState(editor, caret);

  let approveLabel: string = messages.scene.approve;
  if (isApproving) {
    approveLabel = isSaving ? messages.scene.savingBeforeApprove : messages.scene.approving;
  }

  return (
    <>
      {isDirty && (
        <>
          <Button
            size="sm"
            variant="ghost"
            onClick={onDiscard}
            disabled={isBusy || isSaving || isApproving}
            data-keeps-draft=""
          >
            {messages.common.discard}
          </Button>
          <Button
            size="sm"
            onClick={onSave}
            isLoading={isSaving && !isApproving}
            disabled={isBusy || isApproving}
          >
            {isSaving && !isApproving ? messages.common.saving : messages.common.save}
          </Button>
        </>
      )}
      <Button
        size="sm"
        variant="primary"
        onClick={onApprove}
        data-shortcut="approve"
        isLoading={isApproving}
        disabled={isBusy || !canApprove}
      >
        {approveLabel}
      </Button>
    </>
  );
}

export function SvgIcon({ path }: { path: string }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="size-4">
      <path d={path} />
    </svg>
  );
}

interface SceneActionButtonProps {
  variant: "icons" | "list";
  label: string;
  onClick: () => void;
  disabled: boolean;
  icon: ReactNode;
  isDanger?: boolean;
  /** Clicking it does not save the narration on blur (the split reads the caret first). */
  keepsDraft?: boolean;
}

/** One scene action: an icon button with its label as the name and tooltip, or a full row. */
export function SceneActionButton({
  variant,
  label,
  onClick,
  disabled,
  icon,
  isDanger = false,
  keepsDraft = false,
}: SceneActionButtonProps) {
  const draftAttribute = keepsDraft ? { [KEEP_DRAFT_ATTRIBUTE]: "" } : {};
  if (variant === "list") {
    return (
      <button
        type="button"
        {...draftAttribute}
        onClick={onClick}
        disabled={disabled}
        className={`flex min-h-control w-full items-center gap-3 rounded-control px-2 py-1 text-left text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-40 ${
          isDanger
            ? "text-danger-strong hover:bg-danger-surface"
            : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
        }`}
      >
        <span className="shrink-0">{icon}</span>
        {label}
      </button>
    );
  }
  return (
    <Button
      variant="ghost"
      {...draftAttribute}
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className={`size-8 px-0 ${isDanger ? "hover:bg-danger-surface hover:text-danger-strong" : ""}`}
    >
      {icon}
    </Button>
  );
}

/**
 * M36: a scene's move, split, merge, and delete behind one compact "Scene actions" button.
 * The panel closes on a choice, Escape, or a click outside; the dialogs the actions open live
 * outside it, so closing it never closes them.
 */
export function SceneActionsMenu({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const [isOpen, setIsOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    function handlePointer(event: PointerEvent) {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) {
        setIsOpen(false);
      }
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setIsOpen(false);
      }
    }
    document.addEventListener("pointerdown", handlePointer);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("pointerdown", handlePointer);
      document.removeEventListener("keydown", handleKey);
    };
  }, [isOpen]);

  return (
    <div ref={rootRef} className="relative self-start">
      <Button
        size="sm"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={() => setIsOpen((value) => !value)}
      >
        {messages.workspace.sceneActions}
        <Icon name="chevronDown" className="size-3.5" />
      </Button>
      <div
        id={panelId}
        onClick={() => setIsOpen(false)}
        className={`absolute left-0 top-full z-20 mt-1 w-64 flex-col gap-0.5 rounded-card border border-border bg-surface p-1 shadow-mid ${
          isOpen ? "flex" : "hidden"
        }`}
      >
        {children}
      </div>
    </div>
  );
}
