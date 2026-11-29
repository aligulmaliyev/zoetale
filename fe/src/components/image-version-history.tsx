"use client";

import { useId, useState } from "react";

import type { AspectRatio } from "@/components/scene-image-card";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { MediaImage } from "@/components/ui/media-image";
import { VersionComparison, comparisonPair, togglePick } from "@/components/version-compare";
import { useImageVersions, useRestoreImageVersion } from "@/hooks/use-storyboard";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { SceneChangeRead, SceneRead } from "@/lib/api-client";
import { canRestoreVersion, wasMadeFromOtherPrompt } from "@/lib/storyboard";

const THUMBNAIL_SIZES = "96px";

interface ImageVersionHistoryProps {
  projectId: string;
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: AspectRatio;
  /** Restoring is blocked, e.g. while the image is generating or the prompt needs approval. */
  isDisabled: boolean;
  onRestored: (result: SceneChangeRead) => void;
  /** Open from the start (the workspace's Versions tab). */
  isInitiallyOpen?: boolean;
}

/** Every image version of a scene (loaded when opened), with restore for older ones; any two
 * finished versions (or one beside the current) are compared side by side. */
export function ImageVersionHistory({
  projectId,
  scene,
  sceneNumber,
  aspectRatio,
  isDisabled,
  onRestored,
  isInitiallyOpen = false,
}: ImageVersionHistoryProps) {
  const messages = useMessages();
  const { locale } = useLocale();
  const panelId = useId();
  const [isOpen, setIsOpen] = useState(isInitiallyOpen);
  const [pickedIds, setPickedIds] = useState<string[]>([]);
  const versions = useImageVersions(scene.id, isOpen);
  const restore = useRestoreImageVersion(projectId);
  const finished = (versions.data ?? []).filter((version) => version.file_url !== null);
  const pair = comparisonPair(finished, pickedIds);

  if (!scene.current_image) {
    return null;
  }

  function handleRestore(assetId: string) {
    restore.mutate(
      { sceneId: scene.id, assetId },
      {
        onSuccess: (result) => {
          setPickedIds([]);
          onRestored(result);
        },
      },
    );
  }

  function compareSide(version: (typeof finished)[number]) {
    return {
      id: version.id,
      version: version.version,
      fileUrl: version.file_url ?? "",
      caption: version.is_current
        ? messages.imageVersions.currentImage
        : messages.imageVersions.selectedImage(version.version),
      alt: messages.image.alt(sceneNumber, version.version),
      canRestore: canRestoreVersion(version),
    };
  }

  function compareButton(version: (typeof finished)[number]) {
    return (
      <Button
        size="sm"
        variant="ghost"
        className="aria-pressed:bg-surface-pressed aria-pressed:text-foreground"
        aria-pressed={pickedIds.includes(version.id)}
        aria-label={messages.imageVersions.compareLabel(version.version)}
        onClick={() => setPickedIds((current) => togglePick(current, version.id))}
      >
        {messages.imageVersions.compare}
      </Button>
    );
  }

  return (
    <div className="border-t border-border pt-3">
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={panelId}
        onClick={() => setIsOpen((open) => !open)}
        className={`flex items-center gap-1 rounded-control text-sm font-medium text-muted-strong hover:text-foreground ${FOCUS_RING}`}
      >
        <span aria-hidden="true" className={`transition-transform ${isOpen ? "rotate-90" : ""}`}>
          ›
        </span>
        {messages.imageVersions.toggle(versions.data?.length ?? null)}
      </button>

      {isOpen && (
        <div id={panelId} className="mt-3 flex flex-col gap-3">
          {versions.isPending && (
            <p role="status" className="text-sm text-muted">
              {messages.imageVersions.loading}
            </p>
          )}
          {versions.isError && (
            <Alert tone="error">
              <span className="flex flex-wrap items-center gap-2">
                {messages.imageVersions.loadError}
                <Button size="sm" onClick={() => void versions.refetch()}>
                  {messages.common.retry}
                </Button>
              </span>
            </Alert>
          )}
          {restore.error && <ErrorAlert error={restore.error} onDismiss={() => restore.reset()} />}
          {pair && (
            <VersionComparison
              title={messages.imageVersions.comparisonTitle}
              kind="image"
              aspectRatio={aspectRatio}
              sides={[compareSide(pair[0]), compareSide(pair[1])]}
              restoringId={restore.isPending ? restore.variables.assetId : null}
              isRestoreDisabled={isDisabled}
              onRestore={handleRestore}
            />
          )}
          {!pair && pickedIds.length === 1 && (
            <p className="text-xs text-muted">{messages.versionCompare.pickOneMore}</p>
          )}
          {versions.data?.length === 0 && (
            <p className="text-sm text-muted">{messages.imageVersions.empty}</p>
          )}
          {versions.data && versions.data.length > 0 && (
            <ul
              aria-label={messages.imageVersions.toggle(versions.data.length)}
              className="flex flex-col gap-2"
            >
              {versions.data.map((version) => {
                const isRestoring = restore.isPending && restore.variables.assetId === version.id;
                return (
                  <li key={version.id} className="flex items-center gap-3">
                    <div className="size-16 shrink-0 overflow-hidden rounded-control bg-surface-subtle">
                      {version.file_url ? (
                        <MediaImage
                          fileUrl={version.file_url}
                          alt={messages.image.alt(sceneNumber, version.version)}
                          sizes={THUMBNAIL_SIZES}
                          isThumbnail
                          className="size-full object-cover"
                        />
                      ) : (
                        <span className="flex size-full items-center justify-center text-center text-xs text-muted">
                          {messages.imageVersions.noFile}
                        </span>
                      )}
                    </div>
                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium">
                          {messages.imageVersions.version(version.version)}
                        </span>
                        {version.is_current ? (
                          <span className="text-xs font-medium text-foreground">
                            {messages.imageVersions.current}
                          </span>
                        ) : (
                          <StatusBadge status={version.status} />
                        )}
                      </div>
                      <span className="text-xs text-muted">
                        {formatDateTime(version.created_at, locale)}
                        {wasMadeFromOtherPrompt(version, scene.image_prompt) &&
                          ` · ${messages.imageVersions.otherPrompt}`}
                      </span>
                    </div>
                    <div className="flex shrink-0 flex-wrap justify-end gap-1">
                      {version.file_url && finished.length > 1 && compareButton(version)}
                      {canRestoreVersion(version) && (
                        <Button
                          size="sm"
                          onClick={() => handleRestore(version.id)}
                          isLoading={isRestoring}
                          disabled={isDisabled || restore.isPending}
                          aria-label={messages.imageVersions.restoreLabel(version.version)}
                          title={messages.imageVersions.restoredHint}
                        >
                          {isRestoring
                            ? messages.imageVersions.restoring
                            : messages.imageVersions.restore}
                        </Button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
