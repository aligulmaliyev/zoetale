import type { JobRead } from "@/lib/api-client";

/**
 * A job's progress (polled every 2 s). Until the job reports a percent (queued, or just
 * started) the bar is indeterminate and says `queuedText`.
 */
export function JobProgressBar({
  job,
  label,
  queuedText,
}: {
  job: JobRead | null;
  label: string;
  queuedText: string;
}) {
  const percent = job?.status === "running" ? job.progress_percent : null;
  const isKnown = percent !== null && percent !== undefined;
  return (
    <div className="flex flex-col gap-2">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={isKnown ? percent : undefined}
        aria-valuetext={isKnown ? `${percent}%` : queuedText}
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
      <p className="text-xs tabular-nums">{isKnown ? `${percent}%` : queuedText}</p>
    </div>
  );
}
