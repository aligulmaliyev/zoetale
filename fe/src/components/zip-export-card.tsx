"use client";

import { JobProgressBar } from "@/components/job-progress-bar";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { workPose, Zoe } from "@/components/zoe";
import { useExportZip } from "@/hooks/use-export";
import { useMessages } from "@/i18n/locale-provider";
import { seriesZipUrl, type JobRead } from "@/lib/api-client";
import { formatBytes, isZipAvailable } from "@/lib/export";

interface ZipExportCardProps {
  seriesId: string;
  completedCount: number;
  /** The newest ZIP export job, refetched while it runs. */
  latestJob: JobRead | null;
  now: number;
}

export function ZipExportCard({ seriesId, completedCount, latestJob, now }: ZipExportCardProps) {
  const messages = useMessages();
  const exportZip = useExportZip(seriesId);
  const isMaking = latestJob?.status === "queued" || latestJob?.status === "running";
  const result = latestJob?.result as { file_name?: string; size_bytes?: number } | null;
  const isAvailable = latestJob !== null && isZipAvailable(latestJob, now);

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold">{messages.export.zipTitle}</h2>
        <p className="text-sm text-muted-strong">{messages.export.zipIntro}</p>
        <p className="text-sm font-medium">
          {completedCount > 0 ? messages.export.zipCount(completedCount) : messages.export.zipNone}
        </p>
      </div>
      {isMaking ? (
        <div className="flex items-center gap-4">
          <Zoe pose={workPose(latestJob?.status)} size={64} />
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <p className="text-sm font-medium">{messages.export.zipMaking}</p>
            <JobProgressBar
              job={latestJob}
              label={messages.export.zipProgressLabel}
              queuedText={messages.export.queued}
            />
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          {isAvailable && latestJob && (
            <a
              href={seriesZipUrl(seriesId, latestJob.id)}
              download
              className={buttonClasses("primary")}
            >
              {messages.export.zipDownload}
            </a>
          )}
          <Button
            variant={isAvailable ? "secondary" : "primary"}
            onClick={() => exportZip.mutate()}
            isLoading={exportZip.isPending}
            disabled={completedCount === 0}
          >
            {latestJob ? messages.export.zipAgain : messages.export.zipStart}
          </Button>
          {isAvailable && result?.file_name && (
            <p className="text-sm text-muted-strong">
              {messages.export.zipReady(result.file_name, formatBytes(result.size_bytes ?? 0))}
            </p>
          )}
        </div>
      )}
      {!isMaking && latestJob?.status === "succeeded" && !isAvailable && (
        <Alert tone="info">{messages.export.zipExpired}</Alert>
      )}
      {!isMaking && latestJob?.status === "failed" && (
        <Alert tone="error" title={messages.export.zipFailed}>
          {latestJob.error_message}
        </Alert>
      )}
      {exportZip.error && (
        <ErrorAlert error={exportZip.error} onDismiss={() => exportZip.reset()} />
      )}
    </Card>
  );
}
