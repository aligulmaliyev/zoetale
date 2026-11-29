"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";

import { AmountText } from "@/components/credits";
import { LimitHint } from "@/components/limit-hint";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useCancelJob, useCancellingJobIds } from "@/hooks/use-project";
import { useClipsEta } from "@/hooks/use-animation";
import { FOCUS_RING } from "@/components/ui/button";
import { formatTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  eventHref,
  formatEta,
  groupEvents,
  jobHref,
  jobOwner,
  waitingLabel,
} from "@/lib/account-jobs";
import type { AccountEventRead, AccountJobRead, JobType } from "@/lib/api-client";

function Owner({ title, context }: { title: string; context: string | null }) {
  return (
    <span className="text-muted">
      {" · "}
      {title}
      {context && <span className="text-faint"> ({context})</span>}
    </span>
  );
}

/** "1:05": a clip's time so far. */
function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

/** M36: a clip job's state (our slot, RunPod's queue, running), time so far, and time left
 * (estimates), from the project's clip ETA. */
function ClipEtaMeta({ job }: { job: AccountJobRead }) {
  const messages = useMessages();
  const { data } = useClipsEta(job.project_id ?? null, true);
  const clip = data?.clips.find((item) => item.job_id === job.id);
  if (!clip) {
    return null;
  }
  const text = messages.accountJobs;
  return (
    <span className="timecode flex flex-wrap gap-2 text-2xs text-muted">
      <span className="text-info-strong">{text.clipStates[clip.state]}</span>
      <span>{text.elapsed(formatElapsed(clip.elapsed_seconds))}</span>
      <span>{text.left(formatEta(clip.remaining_seconds, messages))}</span>
    </span>
  );
}

/** A clip waiting on RunPod: cancelling it stops it there, and its GPU time so far is charged. */
const RUNPOD_JOB_TYPES: ReadonlySet<JobType> = new Set(["generate_clip"]);

/** M36: "Cancel" for a queued job (a clip asks first), or "Cancelling…" once asked while
 * the job waits on RunPod. A job a handler is running cannot be cancelled. */
export function CancelJobButton({
  job,
  isCancelRequested = false,
}: {
  job: { id: string; job_type: JobType; status: string; project_id: string | null };
  isCancelRequested?: boolean;
}) {
  const messages = useMessages();
  const text = messages.cancelJob;
  const cancel = useCancelJob(job.project_id);
  const cancellingIds = useCancellingJobIds();
  const [isConfirming, setIsConfirming] = useState(false);
  if (job.status !== "queued") {
    return null;
  }
  if (isCancelRequested || cancellingIds.includes(job.id)) {
    return (
      <span role="status" className="shrink-0 text-2xs text-muted">
        {text.cancelling}
      </span>
    );
  }
  const label = messages.generation.jobTypes[job.job_type];
  const isRunPod = RUNPOD_JOB_TYPES.has(job.job_type);
  function run() {
    cancel.mutate(job.id, { onSettled: () => setIsConfirming(false) });
  }
  return (
    <span className="flex shrink-0 flex-col items-end gap-1">
      <Button
        size="sm"
        variant="ghost"
        onClick={() => (isRunPod ? setIsConfirming(true) : run())}
        isLoading={cancel.isPending}
        aria-label={text.label(label)}
      >
        {text.cancel}
      </Button>
      {cancel.error && <ErrorAlert error={cancel.error} onDismiss={() => cancel.reset()} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.clipTitle}
        confirmLabel={text.confirm}
        isConfirming={cancel.isPending}
        onConfirm={run}
        onCancel={() => setIsConfirming(false)}
      >
        <p>{text.clipBody}</p>
      </ConfirmDialog>
    </span>
  );
}

/** The jobs that run or wait: what each works for, how far it is, its place in the queue,
 * the time it may still take, and the money it holds; each row opens its stage and scene. */
export function ActiveJobList({ jobs }: { jobs: AccountJobRead[] }) {
  const messages = useMessages();
  if (jobs.length === 0) {
    return <p className="text-xs text-muted">{messages.shell.jobsEmpty}</p>;
  }
  return (
    <ul className="flex flex-col gap-1.5">
      {jobs.map((job) => {
        const label = messages.generation.jobTypes[job.job_type];
        const isRunning = job.status === "running" || (job.wait_count > 0 && !job.queue_position);
        const percent = job.status === "running" ? job.progress_percent : null;
        const hasPercent = percent !== null && percent !== undefined;
        const href = jobHref(job);
        const meta = [
          // A clip row shows its own time left (below).
          job.job_type !== "generate_clip" &&
          job.eta_seconds !== null &&
          job.eta_seconds !== undefined
            ? formatEta(job.eta_seconds, messages)
            : null,
        ].filter((item) => item !== null);
        const reservedUsd = job.estimated_cost_usd;
        const body = (
          <>
            <span className="flex min-w-0 items-center justify-between gap-3 text-xs">
              <span className="min-w-0 truncate">
                <span className="font-medium text-foreground">{label}</span>
                <Owner {...jobOwner(job, messages)} />
              </span>
              {hasPercent ? (
                <span className="timecode shrink-0 text-info-strong">{percent}%</span>
              ) : (
                <span className="shrink-0 text-2xs text-muted">
                  {job.status === "running"
                    ? messages.generation.status.running
                    : waitingLabel(job, messages)}
                </span>
              )}
            </span>
            <span
              role="progressbar"
              aria-label={messages.generation.progressLabel(label)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={hasPercent ? percent : undefined}
              className="block h-[3px] overflow-hidden rounded-pill bg-border"
            >
              {hasPercent ? (
                <span
                  className="block h-full rounded-pill bg-info transition-[width] duration-700"
                  style={{ width: `${percent}%` }}
                />
              ) : (
                <span
                  className={`block h-full w-1/3 rounded-pill bg-info ${isRunning ? "motion-safe:animate-pulse" : "opacity-40"}`}
                />
              )}
            </span>
            {job.job_type === "generate_clip" && job.project_id && <ClipEtaMeta job={job} />}
            {(meta.length > 0 || Boolean(reservedUsd)) && (
              <span className="timecode flex gap-2 text-2xs text-muted">
                {meta.map((item) => (
                  <span key={item}>{item}</span>
                ))}
                {reservedUsd ? (
                  <span>
                    <AmountText usd={reservedUsd}>
                      {(amount) => messages.accountJobs.reserved(amount)}
                    </AmountText>
                  </span>
                ) : null}
              </span>
            )}
          </>
        );
        const classes =
          "flex flex-col gap-1.5 rounded-card border border-divider bg-surface-subtle p-2.5";
        return (
          <li key={job.id} className="flex items-start gap-1">
            {href ? (
              <Link
                href={href}
                className={`${classes} min-w-0 flex-1 hover:border-border-strong ${FOCUS_RING}`}
              >
                {body}
              </Link>
            ) : (
              <div className={`${classes} min-w-0 flex-1`}>{body}</div>
            )}
            <CancelJobButton job={job} />
          </li>
        );
      })}
    </ul>
  );
}

function FinishedRow({
  tone,
  href,
  title,
  owner,
  time,
  count = 1,
  children,
}: {
  tone: "success" | "danger" | "neutral";
  href: string | null;
  title: string;
  owner: ReactNode;
  time: string;
  count?: number;
  children?: ReactNode;
}) {
  const messages = useMessages();
  const dot = { success: "bg-success", danger: "bg-danger", neutral: "bg-faint" }[tone];
  return (
    <li className="flex gap-2 py-1.5 text-xs">
      <span aria-hidden="true" className={`mt-1.5 size-1.5 shrink-0 rounded-pill ${dot}`} />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex min-w-0 items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate">
            {href ? (
              <Link
                href={href}
                className={`rounded-control font-medium text-foreground hover:underline ${FOCUS_RING}`}
              >
                {title}
              </Link>
            ) : (
              <span className="font-medium text-foreground">{title}</span>
            )}
            {owner}
          </span>
          {count > 1 && (
            <span
              className="timecode shrink-0 rounded-pill bg-surface-subtle px-2 text-2xs text-muted-strong"
              aria-label={messages.home.eventCount(count)}
            >
              ×{count}
            </span>
          )}
          <span className="timecode shrink-0 text-2xs text-faint">{time}</span>
        </div>
        {children}
      </div>
    </li>
  );
}

function Failure({ errorMessage }: { errorMessage: string | null | undefined }) {
  return (
    <>
      {errorMessage && <p className="line-clamp-2 text-2xs text-muted-strong">{errorMessage}</p>}
      <div className="text-2xs text-muted [&_p]:text-2xs">
        <LimitHint errorMessage={errorMessage} />
      </div>
    </>
  );
}

/** The jobs that finished last: done or failed (with why, and when a quota is the cause,
 * when it resets), each linking to where its work is. */
export function RecentJobList({ jobs }: { jobs: AccountJobRead[] }) {
  const messages = useMessages();
  const { locale } = useLocale();
  if (jobs.length === 0) {
    return <p className="text-xs text-muted">{messages.accountJobs.recentEmpty}</p>;
  }
  return (
    <ul className="flex flex-col divide-y divide-divider">
      {jobs.map((job) => {
        const isFailed = job.status === "failed";
        const status = messages.generation.status[isFailed ? "failed" : "succeeded"];
        return (
          <FinishedRow
            key={job.id}
            tone={isFailed ? "danger" : "success"}
            href={jobHref(job)}
            title={`${messages.generation.jobTypes[job.job_type]} · ${status}`}
            owner={<Owner {...jobOwner(job, messages)} />}
            time={job.finished_at ? formatTime(new Date(job.finished_at), locale) : ""}
          >
            {isFailed && <Failure errorMessage={job.error_message} />}
          </FinishedRow>
        );
      })}
    </ul>
  );
}

/** The latest events: jobs that finished and voices the app replaced. */
/** M36: the latest events, the same kind of work on one project within ten minutes folded
 * into one row with its count; a failure fixed since is shown neutral. `limit` counts rows. */
export function EventList({ events, limit }: { events: AccountEventRead[]; limit?: number }) {
  const messages = useMessages();
  const { locale } = useLocale();
  if (events.length === 0) {
    return <p className="text-xs text-muted">{messages.home.eventsEmpty}</p>;
  }
  const groups = groupEvents(events).slice(0, limit);
  return (
    <ul className="flex flex-col divide-y divide-divider">
      {groups.map(({ event, count }) => {
        const time = formatTime(new Date(event.occurred_at), locale);
        const owner = <Owner {...jobOwner(event, messages)} />;
        if (event.kind === "voice_replaced" || !event.job_type) {
          const name = event.character_name ?? messages.voiceReplacements.narrator;
          return (
            <FinishedRow
              key={event.id}
              tone="neutral"
              href={eventHref(event)}
              title={messages.home.voiceReplaced(name)}
              owner={owner}
              time={time}
            >
              {event.previous_voice && event.new_voice && (
                <p className="timecode truncate text-2xs text-muted">
                  {event.previous_voice} → {event.new_voice}
                </p>
              )}
            </FinishedRow>
          );
        }
        const isFailed = event.kind === "job_failed";
        const isFixed = isFailed && !event.is_unresolved;
        const status = messages.generation.status[isFailed ? "failed" : "succeeded"];
        return (
          <FinishedRow
            key={event.id}
            tone={isFixed ? "neutral" : isFailed ? "danger" : "success"}
            href={eventHref(event)}
            title={`${messages.generation.jobTypes[event.job_type]} · ${status}`}
            owner={owner}
            time={time}
            count={count}
          >
            {isFixed ? (
              <p className="text-2xs text-muted">{messages.home.fixedSince}</p>
            ) : (
              isFailed && <Failure errorMessage={event.error_message} />
            )}
          </FinishedRow>
        );
      })}
    </ul>
  );
}
