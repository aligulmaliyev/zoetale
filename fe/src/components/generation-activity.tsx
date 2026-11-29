"use client";

import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Icon } from "@/components/ui/icon";
import { JobProgressBar } from "@/components/job-progress-bar";
import { workPose, Zoe } from "@/components/zoe";
import { useNotificationPermission } from "@/hooks/use-job-notifications";
import { useMessages } from "@/i18n/locale-provider";
import type { JobRead, JobStatus } from "@/lib/api-client";
import { isNotifiedJobType } from "@/lib/notifications";

const STATUS_TONES: Record<JobStatus, BadgeTone> = {
  queued: "neutral",
  running: "info",
  succeeded: "success",
  failed: "danger",
};

export function GenerationActivity({ jobs }: { jobs: JobRead[] }) {
  const messages = useMessages();
  const { permission, request } = useNotificationPermission();
  const hasLongJob = jobs.some((job) => isNotifiedJobType(job.job_type));
  if (jobs.length === 0) {
    return null;
  }

  return (
    <Card className="flex flex-col gap-4 border-info/35 p-4" role="status">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <Zoe
            pose={workPose(jobs.some((job) => job.status === "running") ? "running" : "queued")}
            size={64}
          />
          <h2 className="text-sm font-semibold">{messages.generation.title}</h2>
          <span className="timecode text-xs text-muted">
            {messages.generation.activeCount(jobs.length)}
          </span>
        </div>
        <Badge tone="info">{messages.generation.inProgress}</Badge>
      </header>

      <ul className="grid gap-3 sm:grid-cols-2">
        {jobs.map((job) => {
          const label = messages.generation.jobTypes[job.job_type];
          return (
            <li
              key={job.id}
              className="flex min-w-0 flex-col gap-2 rounded-control border border-border bg-surface-subtle p-3"
            >
              <div className="flex min-w-0 items-center justify-between gap-3">
                <span className="min-w-0 truncate text-sm font-medium">{label}</span>
                <Badge tone={STATUS_TONES[job.status]}>
                  {messages.generation.status[job.status]}
                </Badge>
              </div>
              <JobProgressBar
                job={job}
                label={messages.generation.progressLabel(label)}
                queuedText={messages.generation.queued}
              />
            </li>
          );
        })}
      </ul>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted">{messages.generation.leavePage}</p>
        {hasLongJob && permission === "default" && (
          <Button size="sm" variant="ghost" onClick={() => void request()}>
            <Icon name="bell" />
            {messages.notifications.enable}
          </Button>
        )}
        {hasLongJob && permission === "granted" && (
          <p className="inline-flex items-center gap-2 text-xs text-muted-strong">
            <Icon name="bell" className="size-3.5" />
            {messages.notifications.enabled}
          </p>
        )}
      </div>
    </Card>
  );
}
