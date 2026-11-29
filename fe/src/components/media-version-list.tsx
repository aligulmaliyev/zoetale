"use client";

import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { mediaUrl, type ContentStatus } from "@/lib/api-client";
import { formatDuration } from "@/lib/voiceover";

/** What every versioned speech or render asset has. */
export interface MediaVersion {
  id: string;
  version: number;
  is_current: boolean;
  status: ContentStatus;
  file_url: string | null;
  created_at: string;
  duration_ms: number | null;
}

/** M36: an older, finished version can be made current again (it goes back to review). */
export function canUseVersionAgain(version: MediaVersion): boolean {
  return !version.is_current && version.file_url !== null && version.status === "draft";
}

interface MediaVersionListProps {
  kind: "audio" | "video";
  versions: {
    data: MediaVersion[] | undefined;
    isPending: boolean;
    isError: boolean;
    refetch: () => unknown;
  };
  /** The version being restored, if any. */
  restoringId: string | null;
  restoreError: unknown;
  onDismissError: () => void;
  /** Restoring is blocked (e.g. something is generating). */
  isDisabled: boolean;
  onRestore: (assetId: string) => void;
}

/** M36: every version of a scene's audio, a line's audio, or a render, newest first, each
 * playable, with "Use this version" on finished older ones. */
export function MediaVersionList({
  kind,
  versions,
  restoringId,
  restoreError,
  onDismissError,
  isDisabled,
  onRestore,
}: MediaVersionListProps) {
  const messages = useMessages();
  const { locale } = useLocale();
  const text = messages.imageVersions;
  if (versions.isPending) {
    return (
      <p role="status" className="text-xs text-muted">
        {text.loading}
      </p>
    );
  }
  if (versions.isError) {
    return (
      <Alert tone="error">
        <span className="flex flex-wrap items-center gap-2">
          {text.loadError}
          <Button size="sm" onClick={() => void versions.refetch()}>
            {messages.common.retry}
          </Button>
        </span>
      </Alert>
    );
  }
  const items = versions.data ?? [];
  if (items.length === 0) {
    return <p className="text-xs text-muted">{text.empty}</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      {restoreError !== null && restoreError !== undefined && (
        <ErrorAlert error={restoreError} onDismiss={onDismissError} />
      )}
      <ul aria-label={text.toggle(items.length)} className="flex flex-col gap-2">
        {items.map((version) => {
          const isRestoring = restoringId === version.id;
          const label = text.version(version.version);
          return (
            <li
              key={version.id}
              className="flex flex-col gap-2 rounded-control border border-divider bg-surface-subtle p-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{label}</span>
                {version.is_current ? (
                  <span className="text-xs font-medium text-foreground">{text.current}</span>
                ) : (
                  <StatusBadge status={version.status} />
                )}
                <span className="timecode ml-auto text-2xs text-muted">
                  {formatDateTime(version.created_at, locale)}
                  {version.duration_ms !== null && ` · ${formatDuration(version.duration_ms)}`}
                </span>
              </div>
              {version.file_url ? (
                kind === "audio" ? (
                  <audio
                    controls
                    preload="none"
                    src={mediaUrl(version.file_url)}
                    aria-label={label}
                    className="h-8 w-full"
                  />
                ) : (
                  <video
                    controls
                    preload="none"
                    src={mediaUrl(version.file_url)}
                    aria-label={label}
                    className="aspect-video w-full rounded-control bg-media"
                  />
                )
              ) : (
                <p className="text-2xs text-muted">{messages.mediaVersions.notFinished}</p>
              )}
              {canUseVersionAgain(version) && (
                <div className="flex justify-end">
                  <Button
                    size="sm"
                    onClick={() => onRestore(version.id)}
                    isLoading={isRestoring}
                    disabled={isDisabled || restoringId !== null}
                    aria-label={text.restoreLabel(version.version)}
                    title={text.restoredHint}
                  >
                    {isRestoring ? text.restoring : text.restore}
                  </Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="text-2xs text-muted">{text.restoredHint}</p>
    </div>
  );
}
