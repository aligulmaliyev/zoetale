"use client";

import { useId, useState, type ReactNode } from "react";

import { PricedLabel } from "@/components/credits";
import { LimitHint } from "@/components/limit-hint";
import { ASPECT_LAYOUTS, type AspectRatio } from "@/components/scene-image-card";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useDesignVersions, useRestoreDesignVersion } from "@/hooks/use-series";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type {
  CharacterChangeRead,
  CharacterDesignAssetRead,
  CharacterView,
} from "@/lib/api-client";

interface DesignViewCardProps {
  characterName: string;
  view: CharacterView;
  design: CharacterDesignAssetRead | null;
  aspectRatio: AspectRatio;
  /** The main design shown next to the turnaround for comparison: no actions. */
  isReadOnly?: boolean;
  /** Actions are blocked (e.g. the main design is not approved yet). */
  isLocked?: boolean;
  isRegenerating?: boolean;
  isApproving?: boolean;
  error?: unknown;
  versionHistory?: ReactNode;
  onRegenerate?: () => void;
  /** M36: what a new version costs (0 or null: no price shown). */
  priceUsd?: number | null;
  onApprove?: () => void;
  onEnlarge: () => void;
}

/** One design view: image, status, regenerate / approve, and its version history. */
export function DesignViewCard({
  characterName,
  view,
  design,
  aspectRatio,
  isReadOnly = false,
  isLocked = false,
  isRegenerating = false,
  isApproving = false,
  error = null,
  versionHistory,
  onRegenerate,
  priceUsd = null,
  onApprove,
  onEnlarge,
}: DesignViewCardProps) {
  const messages = useMessages();
  const headingId = useId();
  const viewName = messages.designView.names[view];
  const status = design?.status ?? null;
  const placeholder =
    "flex size-full flex-col items-center justify-center gap-2 p-3 text-center text-sm";

  let frame: ReactNode;
  if (status === "generating") {
    frame = (
      <div
        role="status"
        className={`${placeholder} animate-pulse bg-surface-subtle text-muted-strong`}
      >
        <Spinner />
        {messages.designView.generating}
      </div>
    );
  } else if (status === "failed") {
    frame = (
      <div role="alert" className={`${placeholder} bg-danger-surface text-danger-strong`}>
        <p className="font-semibold">{messages.designView.failedTitle}</p>
        <p className="line-clamp-4 text-xs break-words">
          {messages.image.failedReason(design?.error_message ?? null)}
        </p>
        <LimitHint errorMessage={design?.error_message} />
      </div>
    );
  } else if (design?.file_url) {
    frame = (
      <button
        type="button"
        onClick={onEnlarge}
        aria-label={messages.designView.enlarge(characterName, viewName)}
        className={`group block size-full cursor-zoom-in bg-surface-subtle ${FOCUS_RING}`}
      >
        <MediaImage
          fileUrl={design.file_url}
          alt={messages.designView.alt(characterName, viewName, design.version)}
          sizes="(min-width: 1024px) 240px, (min-width: 640px) 50vw, 100vw"
          isThumbnail
          className={`size-full object-contain transition-opacity group-hover:opacity-90 ${status === "draft" ? "opacity-60" : ""}`}
        />
      </button>
    );
  } else {
    frame = (
      <div className={`${placeholder} border-2 border-dashed`}>{messages.designView.empty}</div>
    );
  }

  return (
    <Card className={`flex h-full flex-col ${isReadOnly ? "bg-surface-subtle" : ""}`}>
      <article aria-labelledby={headingId} className="flex flex-1 flex-col gap-3 p-3">
        <header className="flex flex-wrap items-center gap-2">
          <h4 id={headingId} className="text-sm font-semibold">
            {viewName}
          </h4>
          {isReadOnly ? (
            <Badge tone="accent">{messages.studio.turnaround.mainReadOnly}</Badge>
          ) : (
            status && <StatusBadge status={status} />
          )}
        </header>
        <div
          className={`${ASPECT_LAYOUTS[aspectRatio].frameClassName} overflow-hidden rounded-control`}
        >
          {frame}
        </div>
        {!isReadOnly && status === "draft" && design?.file_url && (
          <p className="text-xs text-accent-strong">{messages.designView.staleHint}</p>
        )}
        {error !== null && error !== undefined && <ErrorAlert error={error} />}
        {!isReadOnly && (
          <footer className="mt-auto flex flex-wrap items-center justify-end gap-2">
            {/* A view without a design is generated from its step's button (it names the count). */}
            {design && status !== "generating" && onRegenerate && (
              <Button
                size="sm"
                onClick={onRegenerate}
                isLoading={isRegenerating}
                disabled={isLocked}
              >
                {isRegenerating ? (
                  messages.common.starting
                ) : (
                  <PricedLabel label={messages.designView.regenerate} usd={priceUsd} />
                )}
              </Button>
            )}
            {status === "pending_approval" && onApprove && (
              <Button
                size="sm"
                variant="accent"
                onClick={onApprove}
                isLoading={isApproving}
                disabled={isLocked}
              >
                {isApproving ? messages.designView.approving : messages.designView.approve}
              </Button>
            )}
          </footer>
        )}
        {versionHistory}
      </article>
    </Card>
  );
}

interface DesignVersionHistoryProps {
  seriesId: string;
  characterId: string;
  characterName: string;
  view: CharacterView;
  current: CharacterDesignAssetRead | null;
  isDisabled: boolean;
  onRestored: (result: CharacterChangeRead) => void;
}

/** Every version of one design view (loaded when opened), with restore for older ones. */
export function DesignVersionHistory({
  seriesId,
  characterId,
  characterName,
  view,
  current,
  isDisabled,
  onRestored,
}: DesignVersionHistoryProps) {
  const messages = useMessages();
  const { locale } = useLocale();
  const panelId = useId();
  const [isOpen, setIsOpen] = useState(false);
  const versions = useDesignVersions(characterId, view, isOpen);
  const restore = useRestoreDesignVersion(seriesId);
  const viewName = messages.designView.names[view];

  if (!current) {
    return null;
  }

  return (
    <div className="border-t border-border pt-2">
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
        <div id={panelId} className="mt-2 flex flex-col gap-2">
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
          {versions.data && versions.data.length > 0 && (
            <ul className="flex flex-col gap-2">
              {versions.data.map((version) => {
                const canRestore =
                  !version.is_current && version.file_url !== null && version.status === "draft";
                const isRestoring = restore.isPending && restore.variables.assetId === version.id;
                return (
                  <li key={version.id} className="flex items-center gap-2">
                    <div className="size-12 shrink-0 overflow-hidden rounded-control bg-surface-subtle">
                      {version.file_url && (
                        <MediaImage
                          fileUrl={version.file_url}
                          alt={messages.designView.alt(characterName, viewName, version.version)}
                          sizes="48px"
                          isThumbnail
                          className="size-full object-cover"
                        />
                      )}
                    </div>
                    <div className="flex min-w-0 flex-1 flex-col">
                      <span className="text-xs font-medium">
                        {messages.imageVersions.version(version.version)}
                        {version.is_current && (
                          <span className="ml-2 text-foreground">
                            {messages.imageVersions.current}
                          </span>
                        )}
                      </span>
                      <span className="truncate text-xs text-muted">
                        {formatDateTime(version.created_at, locale)}
                      </span>
                    </div>
                    {canRestore && (
                      <Button
                        size="sm"
                        onClick={() =>
                          restore.mutate(
                            { characterId, view, assetId: version.id },
                            { onSuccess: onRestored },
                          )
                        }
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
