"use client";

import { useId, useState, type FocusEvent, type ReactNode } from "react";

import { PricedLabel } from "@/components/credits";
import { LimitHint } from "@/components/limit-hint";
import { ReuseVersionButton } from "@/components/reuse-version-button";
import { KEEP_DRAFT_ATTRIBUTE, TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { RegenerateReasonField } from "@/components/regenerate-reason-field";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { UploadButton } from "@/components/upload-button";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  VersionBadge,
  WarningBadge,
  WorkspaceCentre,
  WorkspaceInspector,
  WorkspaceNotes,
  useWorkspaceKeys,
  type WorkspaceNote,
  type WorkspaceSceneArgs,
} from "@/components/stage-workspace";
import { formatList } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { useProject, useSaveScene, useScenePrices } from "@/hooks/use-project";
import { useEditImage } from "@/hooks/use-storyboard";
import type {
  ImageIssueCode,
  InvalidationRead,
  IssueSeverity,
  RegenerateReasonBody,
  SceneRead,
} from "@/lib/api-client";
import { isImageBlocked } from "@/lib/quota";
import { sendsImageToDraft } from "@/lib/version-reuse";
import { restyleInstruction, restyleNames } from "@/lib/restyle";

/** M36: how an image check's issue is shown; `missing_prop` (M37: and `open_edge`) is
 * always minor. */
export function shownSeverity(issue: { code: ImageIssueCode; severity: IssueSeverity }) {
  return issue.code === "missing_prop" || issue.code === "open_edge" ? "minor" : issue.severity;
}

export type AspectRatio = "16:9" | "9:16";

interface AspectLayout {
  gridClassName: string;
  frameClassName: string;
  /** Rendered image width per breakpoint (page content is at most 896px wide). */
  sizes: string;
}

export const ASPECT_LAYOUTS: Record<AspectRatio, AspectLayout> = {
  "16:9": {
    gridClassName: "grid-cols-1 sm:grid-cols-2",
    frameClassName: "aspect-video",
    sizes: "(min-width: 896px) 432px, (min-width: 640px) 50vw, 100vw",
  },
  "9:16": {
    gridClassName: "grid-cols-1 sm:grid-cols-2 md:grid-cols-3",
    frameClassName: "mx-auto aspect-[9/16] w-full max-w-72 sm:max-w-none",
    sizes: "(min-width: 896px) 280px, (min-width: 768px) 33vw, (min-width: 640px) 50vw, 288px",
  },
};

export function toAspectRatio(value: string): AspectRatio {
  return value === "9:16" ? "9:16" : "16:9";
}

export interface SceneImageCardProps {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
  /** Scene 1: its approved image is the character reference for the others. */
  isReference: boolean;
  imagePrompt: string;
  isDirty: boolean;
  isSaving: boolean;
  isApproving: boolean;
  isRegenerating: boolean;
  /** Image actions are blocked, e.g. the project is back at the Script stage. */
  isLocked: boolean;
  error: unknown;
  /** The version history section, rendered under the actions. */
  versionHistory?: ReactNode;
  /** Replaces the narration preview (episodes: the characters shown and their dialogue). */
  summary?: ReactNode;
  onPromptChange: (value: string) => void;
  onSavePrompt: () => void;
  onDiscardPrompt: () => void;
  onApprove: () => void;
  /** Edit the current image with words (a new version); absent where edits are not offered. */
  onEdit?: (instruction: string) => Promise<unknown>;
  /** M33: with the reason the user picked (optional; added to the prompt as a correction). */
  onRegenerate: (reason?: RegenerateReasonBody) => void;
  /** Use the user's own image instead (a new version waiting for review). */
  /** M52: called only after the likeness consent was ticked (`hasLikenessConsent`). */
  onUpload?: (file: File, hasLikenessConsent: boolean) => Promise<unknown>;
  onEnlarge: () => void;
  /** What a change made on the card (the background crowd) sent back to draft. */
  onInvalidations?: (invalidations: InvalidationRead[]) => void;
}

/** What the Storyboard workspace shares with every scene. */
export interface SceneImageWorkspace {
  args: WorkspaceSceneArgs;
  toolbar: ReactNode;
  notices: ReactNode;
  /** Under the image: what the scene says (narration, or the dialogue). */
  caption: ReactNode;
  /** In the footer next to the scene's own actions (approve every waiting image). */
  footerExtra?: ReactNode;
}

export function SceneImageCard(props: SceneImageCardProps & { workspace?: SceneImageWorkspace }) {
  const {
    scene,
    sceneNumber,
    aspectRatio,
    isReference,
    imagePrompt,
    isDirty,
    isSaving,
    isApproving,
    isRegenerating,
    isLocked,
    error,
    versionHistory,
    summary,
    onPromptChange,
    onSavePrompt,
    onDiscardPrompt,
    onApprove,
    onEdit,
    onRegenerate,
    onUpload,
    onEnlarge,
    onInvalidations,
    workspace,
  } = props;
  const messages = useMessages();
  const { locale } = useLocale();
  const prices = useScenePrices(scene.project_id, scene.id);
  const { data: project } = useProject(scene.project_id);
  const headingId = useId();
  const promptId = useId();
  const promptPanelId = useId();
  const [isEditingPrompt, setIsEditingPrompt] = useState(false);
  const editId = useId();
  const [isEditOpen, setIsEditOpen] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [isSubmittingEdit, setIsSubmittingEdit] = useState(false);
  const [isConfirmingRegenerate, setIsConfirmingRegenerate] = useState(false);
  const [reason, setReason] = useState<RegenerateReasonBody | null>(null);

  function regenerate() {
    onRegenerate(reason ?? undefined);
    setReason(null);
  }

  const image = scene.current_image;
  const status = image?.status ?? null;
  const canGenerate = !isLocked && !isDirty && !isSaving;
  const isPromptOpen = workspace !== undefined || isEditingPrompt || isDirty;
  const needsAttention = isDirty || status === "pending_approval";
  const canRegenerate = image !== null && status !== "generating" && status !== "failed";
  const canEdit = onEdit !== undefined && image?.file_url && canRegenerate;

  useWorkspaceKeys({
    isActive: workspace?.args.isSelected ?? false,
    onMove: (offset) => workspace?.args.selectOffset(offset),
    onApprove: () => {
      if (status === "pending_approval" && !isLocked && !isApproving) {
        onApprove();
      }
    },
    onRegenerate: () => {
      if (canRegenerate && canGenerate && !isRegenerating) {
        setIsConfirmingRegenerate(true);
      }
    },
  });

  function handleBlur(event: FocusEvent<HTMLTextAreaElement>) {
    const next = event.relatedTarget;
    if (next instanceof HTMLElement && next.closest(`[${KEEP_DRAFT_ATTRIBUTE}]`)) {
      return;
    }
    if (isDirty) {
      onSavePrompt();
    }
  }

  const referenceBadge = isReference && (
    <span title={messages.image.referenceHint}>
      <Badge tone="accent">{messages.image.reference}</Badge>
    </span>
  );

  const frame = (
    <ImageFrame
      scene={scene}
      sceneNumber={sceneNumber}
      aspectRatio={aspectRatio}
      sizes={workspace ? "(min-width: 1024px) 60vw, 100vw" : undefined}
      canRetry={canGenerate}
      isRetrying={isRegenerating}
      onRetry={() => onRegenerate()}
      onEnlarge={onEnlarge}
    />
  );

  const staleHint = status === "draft" && image?.file_url && (
    <p className="text-xs text-accent-strong">{messages.image.staleHint}</p>
  );

  const review = image?.review ?? null;
  // M33: majors first, each with its severity.
  const issues = [...(review?.issues ?? [])].sort(
    (first, second) =>
      Number(shownSeverity(second) === "major") - Number(shownSeverity(first) === "major"),
  );
  // M36: a style mismatch on a scene showing cast members drawn in the project's style.
  const restyle =
    project && onEdit && issues.some((issue) => issue.code === "style_mismatch")
      ? restyleNames(project, scene)
      : [];
  const restyleButton = restyle.length > 0 && project && onEdit && (
    <Button
      size="sm"
      className="mt-2"
      title={messages.restyle.hint}
      isLoading={isSubmittingEdit}
      disabled={!canGenerate}
      onClick={() => {
        setIsSubmittingEdit(true);
        onEdit(restyleInstruction(restyle, project.style_prompt))
          .catch(() => undefined)
          .finally(() => setIsSubmittingEdit(false));
      }}
    >
      {
        <PricedLabel
          label={messages.restyle.button(formatList(restyle, locale))}
          usd={prices?.image_usd}
        />
      }
    </Button>
  );
  const qualityNotes = review && (review.is_auto_fix || review.candidate?.is_chosen) && (
    <div className="flex flex-col gap-1 text-xs text-muted-strong">
      {review.is_auto_fix && (
        <p>
          <Badge tone="info">{messages.image.autoFixed}</Badge> {messages.image.autoFixedHint}
        </p>
      )}
      {review.candidate?.is_chosen && (
        <p>
          <Badge tone="info">{messages.image.chosenCandidate}</Badge>{" "}
          {messages.image.chosenCandidateHint}
        </p>
      )}
    </div>
  );
  const reviewAlert = status === "pending_approval" && review && (
    <>
      {qualityNotes}
      {issues.length > 0 && (
        <Alert tone="warning" title={messages.image.reviewTitle}>
          <ul className="list-disc space-y-1 pl-4">
            {issues.map((issue, index) => (
              <li key={`${issue.code}-${index}`}>
                <span className="font-medium">{messages.image.issueCodes[issue.code]}</span>{" "}
                <span
                  className={
                    shownSeverity(issue) === "major" ? "font-medium text-danger" : "text-muted"
                  }
                >
                  ({messages.image.severity[shownSeverity(issue)]})
                </span>
                : {issue.detail}
              </li>
            ))}
          </ul>
          {review.auto_fix_skipped && (
            <p className="mt-1 text-xs">{messages.image.autoFixSkipped[review.auto_fix_skipped]}</p>
          )}
          <p className="mt-1 text-xs">{messages.image.reviewHint}</p>
          {restyleButton}
        </Alert>
      )}
    </>
  );

  const promptEditor = (
    <div className="flex flex-col gap-2">
      {workspace ? (
        <label htmlFor={promptId} className="text-sm font-medium">
          {messages.image.imagePrompt}
        </label>
      ) : (
        <button
          type="button"
          aria-expanded={isPromptOpen}
          aria-controls={promptPanelId}
          onClick={() => setIsEditingPrompt((isOpen) => !isOpen)}
          disabled={isDirty}
          className={`self-start rounded-control text-sm font-medium text-foreground hover:underline disabled:cursor-default disabled:no-underline ${FOCUS_RING}`}
        >
          {messages.image.editPrompt}
        </button>
      )}
      {isPromptOpen && (
        <div id={promptPanelId} className="flex flex-col gap-2">
          {!workspace && (
            <label htmlFor={promptId} className="sr-only">
              {messages.image.imagePrompt}
            </label>
          )}
          <textarea
            id={promptId}
            value={imagePrompt}
            onChange={(event) => onPromptChange(event.target.value)}
            onBlur={handleBlur}
            disabled={status === "generating"}
            rows={workspace ? 5 : 3}
            className={`${TEXTAREA_CLASSES} min-h-20`}
          />
          {(isDirty || isSaving) && (
            <div className="flex flex-wrap items-center justify-end gap-2">
              {isSaving && (
                <span role="status" className="mr-auto text-xs text-muted">
                  {messages.common.saving}
                </span>
              )}
              <Button
                size="sm"
                variant="ghost"
                onClick={onDiscardPrompt}
                disabled={isSaving}
                data-keeps-draft=""
              >
                {messages.common.discard}
              </Button>
              <Button size="sm" onClick={onSavePrompt} isLoading={isSaving}>
                {isSaving ? messages.common.saving : messages.common.save}
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );

  const errorAlert = error !== null && error !== undefined && <ErrorAlert error={error} />;

  const editForm = (isEditOpen || workspace !== undefined) && canEdit && onEdit && (
    <form
      className="flex flex-col gap-2 rounded-control border border-border bg-surface-subtle p-3"
      onSubmit={(event) => {
        event.preventDefault();
        const text = instruction.trim();
        if (!text) {
          return;
        }
        setIsSubmittingEdit(true);
        onEdit(text)
          .then(() => {
            setInstruction("");
            setIsEditOpen(false);
          })
          .catch(() => undefined)
          .finally(() => setIsSubmittingEdit(false));
      }}
    >
      <label htmlFor={editId} className="text-sm font-medium">
        {messages.image.editLabel}
      </label>
      <input
        id={editId}
        value={instruction}
        maxLength={500}
        placeholder={messages.image.editPlaceholder}
        onChange={(event) => setInstruction(event.target.value)}
        className={INPUT_CLASSES}
      />
      <p className="text-xs text-muted">{messages.image.editHint}</p>
      <div className="flex justify-end gap-2">
        {!workspace && (
          <Button size="sm" variant="ghost" onClick={() => setIsEditOpen(false)}>
            {messages.common.cancel}
          </Button>
        )}
        <Button
          size="sm"
          type="submit"
          variant="primary"
          isLoading={isSubmittingEdit}
          disabled={!canGenerate || instruction.trim() === ""}
        >
          {isSubmittingEdit ? messages.image.editing : messages.image.editSubmit}
        </Button>
      </div>
    </form>
  );

  const crowdToggle = (
    <BackgroundCrowdToggle
      scene={scene}
      sceneNumber={sceneNumber}
      isDisabled={isLocked || status === "generating"}
      onInvalidations={onInvalidations}
    />
  );

  const uploadButton = onUpload && status !== "generating" && (
    <UploadButton
      label={messages.ownMedia.uploadImage}
      busyLabel={messages.ownMedia.uploading}
      accept="image/png,image/jpeg,image/webp"
      isDisabled={!canGenerate}
      consent={{
        label: messages.photos.consent,
        choose: messages.ownMedia.chooseImage,
        cancel: messages.common.cancel,
      }}
      onFile={onUpload}
    />
  );

  const reasonField = canRegenerate && (
    <RegenerateReasonField
      kind="image"
      value={reason}
      onChange={setReason}
      isDisabled={!canGenerate || isRegenerating}
    />
  );

  const regenerateButton = canRegenerate && (
    <Button size="sm" onClick={regenerate} isLoading={isRegenerating} disabled={!canGenerate}>
      {isRegenerating ? (
        messages.common.starting
      ) : (
        <PricedLabel label={messages.image.regenerate} usd={prices?.image_usd} />
      )}
    </Button>
  );

  // M36: a draft version with a file can go back to review when its inputs are unchanged.
  const reuseButton = status === "draft" && image?.file_url && !isLocked && (
    <ReuseVersionButton
      projectId={scene.project_id}
      target={{ kind: "image", sceneId: scene.id }}
      isDisabled={!canGenerate}
    />
  );

  // M36: start from an earlier scene's approved image (never scene 1 itself).
  const sourceScenes = (project?.scenes ?? []).filter(
    (item) => item.position < scene.position && item.current_image?.status === "approved",
  );
  const startFrom = sourceScenes.length > 0 && status !== "generating" && !isLocked && (
    <StartFromSceneForm
      scene={scene}
      sources={sourceScenes}
      price={prices?.image_usd}
      isDisabled={!canGenerate}
    />
  );

  const approveButton = status === "pending_approval" && (
    <Button
      size="sm"
      variant="accent"
      onClick={onApprove}
      data-shortcut="approve"
      isLoading={isApproving}
      disabled={isLocked}
    >
      {isApproving ? messages.image.approving : messages.image.approve}
    </Button>
  );

  if (workspace) {
    const heading = messages.scene.heading(sceneNumber);
    const notes: WorkspaceNote[] = [];
    if (isReference) {
      notes.push({ text: messages.image.referenceHint, isWarning: false });
    }
    if (status === "draft" && image?.file_url) {
      notes.push({ text: messages.image.staleHint, isWarning: true });
    }
    const isPortrait = aspectRatio === "9:16";
    return (
      <>
        <WorkspaceCentre
          heading={heading}
          toolbar={workspace.toolbar}
          notices={workspace.notices}
          lanes={workspace.args.lanes}
        >
          <div
            className={`mx-auto flex flex-col gap-3 ${isPortrait ? "viewer-portrait" : "viewer-landscape"}`}
          >
            <div
              className={`${isPortrait ? "aspect-[9/16]" : "aspect-video"} w-full overflow-hidden rounded-control bg-media`}
            >
              {frame}
            </div>
            {reviewAlert}
            <div className="text-sm text-muted-strong">{workspace.caption}</div>
          </div>
        </WorkspaceCentre>
        <WorkspaceInspector
          title={heading}
          subtitle={referenceBadge}
          status={status && <StatusBadge status={status} />}
          tab={workspace.args.tab}
          onTabChange={workspace.args.onTabChange}
          tabs={[
            {
              id: "image",
              label: messages.workspace.tabs.image,
              content: (
                <>
                  {summary}
                  {promptEditor}
                  {crowdToggle}
                  {editForm}
                  {startFrom}
                  {uploadButton && <div className="flex justify-start">{uploadButton}</div>}
                </>
              ),
            },
            {
              id: "versions",
              label: messages.workspace.tabs.versions,
              badge: <VersionBadge version={image?.version} />,
              content: versionHistory,
            },
            {
              id: "notes",
              label: messages.workspace.tabs.notes,
              badge: <WarningBadge count={notes.filter((note) => note.isWarning).length} />,
              content: <WorkspaceNotes notes={notes} />,
            },
          ]}
          footer={
            <>
              {errorAlert}
              {reasonField}
              <div className="flex flex-wrap items-center justify-end gap-2">
                {workspace.footerExtra}
                {reuseButton}
                {regenerateButton}
                {approveButton}
              </div>
            </>
          }
        />
        <ConfirmDialog
          isOpen={isConfirmingRegenerate}
          title={messages.workspace.imageRegenerateTitle(sceneNumber)}
          confirmLabel={
            <PricedLabel label={messages.workspace.regenerate} usd={prices?.image_usd} />
          }
          isConfirming={isRegenerating}
          onConfirm={() => {
            setIsConfirmingRegenerate(false);
            regenerate();
          }}
          onCancel={() => setIsConfirmingRegenerate(false)}
        >
          <p>{messages.workspace.imageRegenerateBody}</p>
        </ConfirmDialog>
      </>
    );
  }

  return (
    <Card className={`flex w-full flex-col ${needsAttention ? "border-l-4 border-l-accent" : ""}`}>
      <article
        aria-labelledby={headingId}
        data-scene-card=""
        tabIndex={-1}
        className="rounded-card focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus flex flex-1 flex-col gap-3 p-4"
      >
        <header className="flex flex-wrap items-center gap-2">
          <h3 id={headingId} className="text-base font-semibold">
            {messages.scene.heading(sceneNumber)}
          </h3>
          {referenceBadge}
          {status && <StatusBadge status={status} />}
        </header>

        <div
          className={`${ASPECT_LAYOUTS[aspectRatio].frameClassName} overflow-hidden rounded-control`}
        >
          {frame}
        </div>

        {summary ?? (
          <p className="line-clamp-3 text-sm text-muted-strong">
            <span className="sr-only">{messages.image.narrationPreview}: </span>
            {scene.narration}
          </p>
        )}

        {staleHint}
        {reviewAlert}
        {promptEditor}
        {crowdToggle}
        {errorAlert}
        {editForm}
        {startFrom}
        {reasonField}

        <footer className="mt-auto flex flex-wrap items-center justify-end gap-2">
          {uploadButton}
          {canEdit && !isEditOpen && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setIsEditOpen(true)}
              disabled={!canGenerate}
            >
              <Icon name="wand" />
              {messages.image.editWithWords}
            </Button>
          )}
          {reuseButton}
          {regenerateButton}
          {approveButton}
        </footer>

        {versionHistory}
      </article>
    </Card>
  );
}

/** M36: "Start from another scene's image": an edit of an earlier scene's approved image,
 * with what should change. */
function StartFromSceneForm({
  scene,
  sources,
  price,
  isDisabled,
}: {
  scene: SceneRead;
  sources: SceneRead[];
  price: number | null | undefined;
  isDisabled: boolean;
}) {
  const messages = useMessages();
  const text = messages.startFrom;
  const editImage = useEditImage(scene.project_id);
  const sceneFieldId = useId();
  const instructionId = useId();
  const [isOpen, setIsOpen] = useState(false);
  const [sourceId, setSourceId] = useState(sources[sources.length - 1]?.id ?? "");
  const [instruction, setInstruction] = useState("");
  // The chosen scene may have lost its approval since; fall back to the nearest one.
  const source = sources.find((item) => item.id === sourceId) ?? sources[sources.length - 1];

  if (!isOpen) {
    return (
      <Button
        size="sm"
        variant="ghost"
        className="self-start"
        onClick={() => setIsOpen(true)}
        disabled={isDisabled}
      >
        <Icon name="image" />
        {text.open}
      </Button>
    );
  }
  return (
    <form
      className="flex flex-col gap-2 rounded-control border border-border bg-surface-subtle p-3"
      onSubmit={(event) => {
        event.preventDefault();
        const value = instruction.trim();
        if (!value || !source) {
          return;
        }
        editImage.mutate(
          { sceneId: scene.id, instruction: value, sourceSceneId: source.id },
          {
            onSuccess: () => {
              setInstruction("");
              setIsOpen(false);
            },
          },
        );
      }}
    >
      <label htmlFor={sceneFieldId} className="text-sm font-medium">
        {text.sceneLabel}
      </label>
      <select
        id={sceneFieldId}
        value={source?.id ?? ""}
        onChange={(event) => setSourceId(event.target.value)}
        className={INPUT_CLASSES}
      >
        {sources.map((item) => (
          <option key={item.id} value={item.id}>
            {text.sceneOption(item.position + 1)}
          </option>
        ))}
      </select>
      <label htmlFor={instructionId} className="text-sm font-medium">
        {text.instructionLabel}
      </label>
      <input
        id={instructionId}
        value={instruction}
        maxLength={500}
        required
        placeholder={text.instructionPlaceholder}
        onChange={(event) => setInstruction(event.target.value)}
        className={INPUT_CLASSES}
      />
      <p className="text-xs text-muted">{text.hint}</p>
      {editImage.error && (
        <ErrorAlert error={editImage.error} onDismiss={() => editImage.reset()} />
      )}
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={() => setIsOpen(false)}>
          {messages.common.cancel}
        </Button>
        <Button
          size="sm"
          type="submit"
          variant="primary"
          isLoading={editImage.isPending}
          disabled={isDisabled || instruction.trim() === ""}
        >
          {editImage.isPending ? text.starting : <PricedLabel label={text.submit} usd={price} />}
        </Button>
      </div>
    </form>
  );
}

interface ImageFrameProps {
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
  /** The image's rendered width (default: the card grid's). */
  sizes?: string;
  canRetry: boolean;
  isRetrying: boolean;
  onRetry: () => void;
  onEnlarge: () => void;
}

function ImageFrame({
  scene,
  sceneNumber,
  aspectRatio,
  sizes,
  canRetry,
  isRetrying,
  onRetry,
  onEnlarge,
}: ImageFrameProps) {
  const messages = useMessages();
  const image = scene.current_image;
  const placeholderClasses =
    "flex size-full flex-col items-center justify-center gap-2 p-4 text-center text-sm";

  if (image?.status === "generating") {
    return (
      <div
        role="status"
        className={`${placeholderClasses} animate-pulse bg-surface-subtle text-muted-strong`}
      >
        <Spinner />
        {messages.image.generating}
      </div>
    );
  }
  if (image?.status === "failed") {
    return (
      <div role="alert" className={`${placeholderClasses} bg-danger-surface text-danger-strong`}>
        <p className="font-semibold">{messages.image.failedTitle}</p>
        <p className="line-clamp-4 text-xs break-words">
          {messages.image.failedReason(image.error_message)}
        </p>
        <LimitHint errorMessage={image.error_message} />
        {isImageBlocked(image.error_message) && <p className="text-sm">{messages.image.blocked}</p>}
        <Button size="sm" onClick={onRetry} isLoading={isRetrying} disabled={!canRetry}>
          {messages.common.retry}
        </Button>
      </div>
    );
  }
  if (image?.file_url) {
    return (
      <button
        type="button"
        onClick={onEnlarge}
        aria-label={messages.image.enlarge(sceneNumber)}
        className={`group block size-full cursor-zoom-in bg-surface-subtle ${FOCUS_RING}`}
      >
        <MediaImage
          fileUrl={image.file_url}
          alt={messages.image.alt(sceneNumber, image.version)}
          sizes={sizes ?? ASPECT_LAYOUTS[aspectRatio].sizes}
          className={`size-full object-cover transition-opacity group-hover:opacity-90 ${image.status === "draft" ? "opacity-60" : ""}`}
        />
      </button>
    );
  }
  return (
    <div className={`${placeholderClasses} border-2 border-dashed`}>{messages.image.empty}</div>
  );
}

/** Release 1.9: a stadium or a busy street may keep its crowd, far behind the main
 * subjects. A switch sends a finished image back to draft, so it asks first. */
function BackgroundCrowdToggle({
  scene,
  sceneNumber,
  isDisabled,
  onInvalidations,
}: {
  scene: SceneRead;
  sceneNumber: number;
  isDisabled: boolean;
  onInvalidations?: (invalidations: InvalidationRead[]) => void;
}) {
  const messages = useMessages();
  const saveScene = useSaveScene(scene.project_id);
  const checkboxId = useId();
  const hintId = useId();
  const [pending, setPending] = useState<boolean | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save(value: boolean) {
    setIsSaving(true);
    setError(null);
    try {
      const result = await saveScene(scene.id, { has_background_crowd: value });
      onInvalidations?.(result.invalidations);
    } catch (caught) {
      setError(caught);
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-start gap-3">
        <input
          id={checkboxId}
          type="checkbox"
          checked={scene.has_background_crowd ?? false}
          disabled={isDisabled || isSaving}
          aria-describedby={hintId}
          onChange={(event) => {
            const value = event.target.checked;
            if (sendsImageToDraft(scene)) {
              setPending(value);
            } else {
              void save(value);
            }
          }}
          className="mt-0.5 size-4 rounded-control border-border accent-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed"
        />
        <div className="min-w-0">
          <label htmlFor={checkboxId} className="text-sm font-medium">
            {messages.image.backgroundCrowd}
          </label>
          <p id={hintId} className="text-xs text-muted">
            {messages.image.backgroundCrowdHint}
          </p>
        </div>
        {isSaving && <Spinner />}
      </div>
      {error !== null && <ErrorAlert error={error} onDismiss={() => setError(null)} />}
      <ConfirmDialog
        isOpen={pending !== null}
        title={messages.image.backgroundCrowdConfirmTitle(sceneNumber)}
        confirmLabel={messages.sceneImageInputs.confirm}
        onConfirm={() => {
          const value = pending;
          setPending(null);
          if (value !== null) {
            void save(value);
          }
        }}
        onCancel={() => setPending(null)}
      >
        <p>{messages.sceneImageInputs.confirmBody(sceneNumber)}</p>
      </ConfirmDialog>
    </div>
  );
}
