"use client";

import { ErrorState } from "@/components/error-state";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { UserFilter } from "@/components/user-filter";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { JobsTable } from "@/components/jobs-table";
import { useToast } from "@/components/ui/toast";
import { useCancelJob, useJobs } from "@/hooks/use-admin";
import { useMessages } from "@/i18n/locale-provider";
import { queryString, type AdminJobRead, type JobFilters } from "@/lib/api-client";
import {
  isJobProvider,
  isJobType,
  JOB_PROVIDERS,
  JOB_STATES,
  JOB_TYPES,
  toJobState,
} from "@/lib/jobs";

export function jobFiltersFrom(params: URLSearchParams): JobFilters {
  const jobType = params.get("job_type");
  const provider = params.get("provider");
  return {
    state: toJobState(params.get("state")),
    jobType: isJobType(jobType) ? jobType : null,
    provider: isJobProvider(provider) ? provider : null,
    userId: params.get("user_id") || null,
  };
}

export function JobsPage() {
  const messages = useMessages();
  const text = messages.jobs;
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { showToast } = useToast();
  const filters = jobFiltersFrom(params);
  const jobs = useJobs(filters);
  const cancel = useCancelJob();
  const [cancelling, setCancelling] = useState<AdminJobRead | null>(null);

  function setFilters(next: Partial<JobFilters>) {
    const merged = { ...filters, ...next };
    router.replace(
      `${pathname}${queryString({
        state: merged.state === "active" ? null : merged.state,
        job_type: merged.jobType,
        provider: merged.provider,
        user_id: merged.userId,
      })}`,
    );
  }

  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Field label={text.state}>
          {(props) => (
            <select
              {...props}
              value={filters.state}
              onChange={(event) => setFilters({ state: toJobState(event.target.value) })}
              className={INPUT_CLASSES}
            >
              {JOB_STATES.map((state) => (
                <option key={state} value={state}>
                  {text.states[state]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={text.type}>
          {(props) => (
            <select
              {...props}
              value={filters.jobType ?? ""}
              onChange={(event) => {
                const value = event.target.value;
                setFilters({ jobType: isJobType(value) ? value : null });
              }}
              className={`${INPUT_CLASSES} timecode`}
            >
              <option value="">{text.allTypes}</option>
              {JOB_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={text.provider}>
          {(props) => (
            <select
              {...props}
              value={filters.provider ?? ""}
              onChange={(event) => {
                const value = event.target.value;
                setFilters({ provider: isJobProvider(value) ? value : null });
              }}
              className={INPUT_CLASSES}
            >
              <option value="">{text.allProviders}</option>
              {JOB_PROVIDERS.map((provider) => (
                <option key={provider} value={provider}>
                  {messages.providers[provider]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <UserFilter
          label={text.user}
          placeholder={text.userPlaceholder}
          onlyLabel={text.onlyUser}
          clearLabel={text.clearUser}
          userId={filters.userId ?? ""}
          onChange={(userId) => setFilters({ userId: userId || null })}
        />
      </div>

      {jobs.error && (
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={jobs.error}
            onRetry={() => void jobs.refetch()}
            isRetrying={jobs.isFetching}
          />
        </div>
      )}
      {cancel.error && <ErrorAlert error={cancel.error} onDismiss={() => cancel.reset()} />}
      {!jobs.data ? (
        !jobs.error && <Loading />
      ) : jobs.data.jobs.length === 0 ? (
        <EmptyState body={text.empty} />
      ) : (
        <Card aria-busy={jobs.isFetching || undefined}>
          <JobsTable
            jobs={jobs.data.jobs}
            onFilterUser={(userId) => setFilters({ userId })}
            renderAction={(job) =>
              job.can_cancel ? (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={text.cancelLabel(job.job_type)}
                  disabled={cancel.isPending}
                  onClick={() => setCancelling(job)}
                >
                  {text.cancel}
                </Button>
              ) : null
            }
          />
        </Card>
      )}

      <ConfirmDialog
        isOpen={cancelling !== null}
        title={text.cancelTitle}
        confirmLabel={text.cancelConfirm}
        isConfirming={cancel.isPending}
        onCancel={() => setCancelling(null)}
        onConfirm={() => {
          if (cancelling === null) return;
          cancel.mutate(cancelling.id, {
            onSuccess: () => {
              setCancelling(null);
              showToast({
                tone: "success",
                message: text.cancelled,
                duration: 4000,
              });
            },
            onError: () => setCancelling(null),
          });
        }}
      >
        {cancelling && (
          <>
            <span className="timecode text-xs text-foreground">{cancelling.job_type}</span>
            {cancelling.owner_email && <> · {cancelling.owner_email}</>}
            <span className="mt-2 block">{text.cancelBody}</span>
          </>
        )}
      </ConfirmDialog>
    </>
  );
}
