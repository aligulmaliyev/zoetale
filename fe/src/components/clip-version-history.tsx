"use client";

import { useId, useState } from "react";

import { AmountText } from "@/components/credits";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { VersionComparison, comparisonPair, togglePick } from "@/components/version-compare";
import { useClipVersions, useRestoreClipVersion } from "@/hooks/use-animation";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { SceneClipChangeRead, SceneRead, VideoClipAssetRead } from "@/lib/api-client";
import type { AspectRatio } from "@/components/scene-image-card";
import { planLabel } from "@/lib/video";

/** An older version with a file can become current again (back to review). */
export function canRestoreClip(version: VideoClipAssetRead): boolean {
  return !version.is_current && version.file_url !== null && version.status !== "generating";
}

interface ClipVersionHistoryProps {
  projectId: string;
  scene: SceneRead;
  aspectRatio: AspectRatio;
  isDisabled: boolean;
  onRestored: (result: SceneClipChangeRead) => void;
  /** Open from the start (the workspace's Versions tab). */
  isInitiallyOpen?: boolean;
}

/** Every clip version of a scene (loaded when opened), with restore for older ones; any two
 * finished versions (or one beside the current) play side by side, in step. */
export function ClipVersionHistory({
  projectId,
  scene,
  aspectRatio,
  isDisabled,
  onRestored,
  isInitiallyOpen = false,
}: ClipVersionHistoryProps) {
  const messages = useMessages();
  const { locale } = useLocale();
  const panelId = useId();
  const [isOpen, setIsOpen] = useState(isInitiallyOpen);
  const [pickedIds, setPickedIds] = useState<string[]>([]);
  const versions = useClipVersions(scene.id, isOpen);
  const restore = useRestoreClipVersion(projectId);
  const text = messages.clipVersions;
  const finished = (versions.data ?? []).filter(
    (version) => version.file_url !== null && version.status !== "generating",
  );
  const pair = comparisonPair(finished, pickedIds);

  if (!scene.current_clip) {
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

  function compareSide(version: VideoClipAssetRead) {
    return {
      id: version.id,
      version: version.version,
      fileUrl: version.file_url ?? "",
      caption: version.is_current
        ? messages.versionCompare.current(version.version)
        : messages.versionCompare.version(version.version),
      alt: messages.versionCompare.clipLabel(version.version),
      canRestore: canRestoreClip(version),
    };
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
        {text.toggle(versions.data?.length ?? null)}
      </button>

      {isOpen && (
        <div id={panelId} className="mt-3 flex flex-col gap-3">
          {versions.isPending && (
            <p role="status" className="text-sm text-muted">
              {text.loading}
            </p>
          )}
          {versions.isError && (
            <Alert tone="error">
              <span className="flex flex-wrap items-center gap-2">
                {text.loadError}
                <Button size="sm" onClick={() => void versions.refetch()}>
                  {messages.common.retry}
                </Button>
              </span>
            </Alert>
          )}
          {restore.error && <ErrorAlert error={restore.error} onDismiss={() => restore.reset()} />}
          {pair && (
            <VersionComparison
              title={messages.versionCompare.title}
              kind="clip"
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
          {versions.data && versions.data.length > 0 && (
            <ul aria-label={text.toggle(versions.data.length)} className="flex flex-col gap-2">
              {versions.data.map((version) => {
                const isRestoring = restore.isPending && restore.variables.assetId === version.id;
                const isOtherImage =
                  version.image_id !== null && version.image_id !== scene.current_image?.id;
                return (
                  <li key={version.id} className="flex items-center gap-3">
                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium">{text.version(version.version)}</span>
                        {version.is_current ? (
                          <span className="text-xs font-medium text-foreground">
                            {text.current}
                          </span>
                        ) : (
                          <StatusBadge status={version.status} />
                        )}
                      </div>
                      <span className="text-xs text-muted">
                        {formatDateTime(version.created_at, locale)}
                        {" · "}
                        <AmountText usd={version.estimated_cost_usd}>
                          {(amount) => text.details(planLabel(version.segment_seconds, 1), amount)}
                        </AmountText>
                        {isOtherImage && ` · ${text.otherImage}`}
                        {version.generation?.seed != null &&
                          ` · ${text.seed(version.generation.seed)}`}
                        {version.generation?.nag_prompt && (
                          <span title={text.nagHint(version.generation.nag_prompt)}>
                            {` · ${text.nag}`}
                          </span>
                        )}
                      </span>
                    </div>
                    <div className="flex shrink-0 flex-wrap justify-end gap-1">
                      {finished.length > 1 && finished.some((item) => item.id === version.id) && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="aria-pressed:bg-surface-pressed aria-pressed:text-foreground"
                          aria-pressed={pickedIds.includes(version.id)}
                          aria-label={text.compareLabel(version.version)}
                          onClick={() => setPickedIds((current) => togglePick(current, version.id))}
                        >
                          {text.compare}
                        </Button>
                      )}
                      {canRestoreClip(version) && (
                        <Button
                          size="sm"
                          onClick={() => handleRestore(version.id)}
                          isLoading={isRestoring}
                          disabled={isDisabled || restore.isPending}
                          aria-label={text.restoreLabel(version.version)}
                          title={text.restoredHint}
                        >
                          {isRestoring ? text.restoring : text.restore}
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
