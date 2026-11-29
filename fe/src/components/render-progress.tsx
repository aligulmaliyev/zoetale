"use client";

import { Card } from "@/components/ui/card";
import { workPose, Zoe } from "@/components/zoe";
import { useMessages } from "@/i18n/locale-provider";
import type { JobRead } from "@/lib/api-client";

/**
 * Progress of the render job, polled every 2 s. Until the job reports a value (queued, or
 * just started) the bar is indeterminate.
 */
export function RenderProgress({ job }: { job: JobRead | null }) {
  const messages = useMessages();
  const percent = job?.status === "running" ? job.progress_percent : null;
  const isKnown = percent !== null && percent !== undefined;
  return (
    <Card className="flex flex-col gap-3 p-5">
      <div className="flex items-center gap-3">
        <Zoe pose={workPose(job?.status)} size={64} />
        <div className="min-w-0 flex-1">
          <h3 className="text-base font-semibold">{messages.render.renderingTitle}</h3>
          <p className="text-sm text-muted-strong">{messages.render.renderingBody}</p>
        </div>
        <p className="text-lg font-semibold tabular-nums" aria-hidden="true">
          {isKnown ? messages.render.progressPercent(percent) : ""}
        </p>
      </div>
      <div
        role="progressbar"
        aria-label={messages.render.progressLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={isKnown ? percent : undefined}
        aria-valuetext={isKnown ? messages.render.progressPercent(percent) : messages.render.queued}
        className="h-2 w-full overflow-hidden rounded-pill bg-surface-subtle"
      >
        {isKnown ? (
          <div
            className="h-full rounded-pill bg-info transition-[width] duration-700"
            style={{ width: `${percent}%` }}
          />
        ) : (
          <div className="h-full w-1/3 animate-pulse rounded-pill bg-info" />
        )}
      </div>
      {!isKnown && <p className="text-xs text-muted">{messages.render.queued}</p>}
    </Card>
  );
}
