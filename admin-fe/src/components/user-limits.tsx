"use client";

import { useId, useState, type FormEvent } from "react";

import { Section } from "@/components/page-header";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { useReconcileStorage, useUpdateUser } from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { AdminUserDetail, AdminUserUpdate } from "@/lib/api-client";
import {
  bytesToGb,
  formatBytes,
  gbToBytes,
  parseGb,
  parseLimit,
  storagePercent,
} from "@/lib/storage";

const MIN_CONCURRENCY = 1;
const MAX_CONCURRENCY = 50;

type LimitField = "job_concurrency" | "video_concurrency" | "storage_quota_bytes";
const LIMIT_FIELDS: readonly LimitField[] = [
  "job_concurrency",
  "video_concurrency",
  "storage_quota_bytes",
];

type Drafts = Record<LimitField, string>;

/** The form's text for an override: empty for the default, GB for the quota. */
function draftsFrom(user: AdminUserDetail): Drafts {
  return {
    job_concurrency: user.job_concurrency === null ? "" : String(user.job_concurrency),
    video_concurrency: user.video_concurrency === null ? "" : String(user.video_concurrency),
    storage_quota_bytes:
      user.storage_quota_bytes === null ? "" : String(bytesToGb(user.storage_quota_bytes)),
  };
}

/** A typed value as the override it asks for: null for the default (empty), undefined when
 * it is not valid. */
function desiredValue(field: LimitField, draft: string): number | null | undefined {
  if (draft.trim() === "") return null;
  if (field === "storage_quota_bytes") {
    const gb = parseGb(draft);
    return gb === null ? undefined : gbToBytes(gb);
  }
  return parseLimit(draft, MIN_CONCURRENCY, MAX_CONCURRENCY) ?? undefined;
}

function StorageUsage({ user }: { user: AdminUserDetail }) {
  const messages = useMessages();
  const text = messages.storage;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const reconcile = useReconcileStorage(user.id);
  const quota = user.effective_storage_quota_bytes;
  const percent = storagePercent(user.storage_used_bytes, quota);
  const isOver =
    percent !== null && user.storage_used_bytes !== null && user.storage_used_bytes > quota;
  const barTone = isOver
    ? "bg-danger"
    : percent !== null && percent >= 90
      ? "bg-accent"
      : "bg-muted-strong";

  return (
    <div className="flex flex-col gap-3 border-b border-divider p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="slate">{text.used}</span>
        <span className="timecode text-sm">
          {text.usedOfQuota(formatBytes(user.storage_used_bytes), formatBytes(quota))}
          {percent !== null && (
            <span className={`ml-2 font-semibold ${isOver ? "text-danger" : ""}`}>
              {text.percent(percent)}
            </span>
          )}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={text.barLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent === null ? undefined : Math.min(100, percent)}
        aria-valuetext={
          percent === null
            ? text.notCounted
            : `${text.usedOfQuota(formatBytes(user.storage_used_bytes), formatBytes(quota))}, ${text.percent(percent)}`
        }
        className="h-2 overflow-hidden rounded-pill bg-surface-raised"
      >
        {percent !== null && (
          <div
            className={`h-full rounded-pill ${barTone}`}
            style={{ width: `${Math.min(100, percent)}%` }}
          />
        )}
      </div>
      <p className="text-xs text-muted">
        {user.storage_reconciled_at
          ? text.countedAt(formatDateTime(user.storage_reconciled_at, locale))
          : text.notCounted}
      </p>
      {isOver && <Alert tone="error">{text.overQuota}</Alert>}
      {user.storage_is_stale && user.storage_reconciled_at && (
        <Alert tone="warning">{text.stale}</Alert>
      )}
      <div>
        <Button
          size="sm"
          isLoading={reconcile.isPending}
          disabled={user.status === "deleting"}
          onClick={() =>
            reconcile.mutate(undefined, {
              onSuccess: () =>
                showToast({ tone: "success", message: text.reconciled, duration: 4000 }),
            })
          }
        >
          {reconcile.isPending ? text.reconciling : text.reconcile}
        </Button>
      </div>
      {reconcile.error && (
        <ErrorAlert error={reconcile.error} onDismiss={() => reconcile.reset()} />
      )}
    </div>
  );
}

function LimitsForm({ user }: { user: AdminUserDetail }) {
  const messages = useMessages();
  const text = messages.storage;
  const { showToast } = useToast();
  const update = useUpdateUser(user.id);
  const formId = useId();
  const [drafts, setDrafts] = useState<Drafts>(() => draftsFrom(user));
  const [isConfirming, setIsConfirming] = useState(false);

  const labels: Record<LimitField, string> = {
    job_concurrency: text.jobConcurrency,
    video_concurrency: text.videoConcurrency,
    storage_quota_bytes: text.storageQuota,
  };
  const effective: Record<LimitField, string> = {
    job_concurrency: String(user.effective_job_concurrency),
    video_concurrency: String(user.effective_video_concurrency),
    storage_quota_bytes: formatBytes(user.effective_storage_quota_bytes),
  };
  const shown = (field: LimitField, value: number | null): string =>
    value === null
      ? text.toDefault
      : field === "storage_quota_bytes"
        ? formatBytes(value)
        : String(value);

  const desired = Object.fromEntries(
    LIMIT_FIELDS.map((field) => [field, desiredValue(field, drafts[field])]),
  ) as Record<LimitField, number | null | undefined>;
  const invalid = LIMIT_FIELDS.filter((field) => desired[field] === undefined);
  // Only what changed is sent; an explicit null resets a limit to the server's default.
  const body: AdminUserUpdate = {};
  for (const field of LIMIT_FIELDS) {
    const value = desired[field];
    if (value !== undefined && value !== user[field]) body[field] = value;
  }
  const changed = LIMIT_FIELDS.filter((field) => field in body);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (invalid.length === 0 && changed.length > 0) setIsConfirming(true);
  }

  return (
    <form id={formId} onSubmit={submit} noValidate className="flex flex-col gap-4 p-4">
      <div>
        <h3 className="text-sm font-semibold">{text.limitsTitle}</h3>
        <p className="mt-1 text-xs text-muted">{text.limitsIntro}</p>
      </div>
      {LIMIT_FIELDS.map((field) => {
        const inputId = `${formId}-${field}`;
        const hintId = `${inputId}-hint`;
        const isQuota = field === "storage_quota_bytes";
        const isInvalid = invalid.includes(field);
        const isDefault = user[field] === null;
        return (
          <div key={field} className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor={inputId} className="text-sm font-medium">
                {labels[field]}
              </label>
              <span className="flex items-center gap-2 text-xs text-muted-strong">
                <span className="timecode">{text.inEffect(effective[field])}</span>
                <Badge tone={isDefault ? "neutral" : "accent"}>
                  {isDefault ? text.isDefault : text.isCustom}
                </Badge>
              </span>
            </div>
            <div className="flex gap-2">
              <input
                id={inputId}
                type="text"
                inputMode={isQuota ? "decimal" : "numeric"}
                value={drafts[field]}
                placeholder={text.defaultPlaceholder}
                aria-invalid={isInvalid || undefined}
                aria-describedby={hintId}
                onChange={(event) =>
                  setDrafts((current) => ({ ...current, [field]: event.target.value }))
                }
                className={`${INPUT_CLASSES} timecode`}
              />
              <Button
                size="sm"
                variant="ghost"
                className="shrink-0"
                aria-label={text.resetLabel(labels[field])}
                disabled={drafts[field] === ""}
                onClick={() => setDrafts((current) => ({ ...current, [field]: "" }))}
              >
                {text.resetToDefault}
              </Button>
            </div>
            <p
              id={hintId}
              className={`text-xs ${isInvalid ? "font-medium text-danger" : "text-muted"}`}
            >
              {isInvalid
                ? isQuota
                  ? text.invalidQuota
                  : text.invalidConcurrency
                : isQuota
                  ? text.quotaHint
                  : text.concurrencyHint}
            </p>
          </div>
        );
      })}
      <div>
        <Button
          type="submit"
          variant="primary"
          isLoading={update.isPending}
          disabled={user.status === "deleting" || invalid.length > 0 || changed.length === 0}
        >
          {update.isPending ? text.saving : text.save}
        </Button>
      </div>
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.confirmTitle}
        confirmLabel={text.save}
        confirmVariant="primary"
        isConfirming={update.isPending}
        onCancel={() => setIsConfirming(false)}
        onConfirm={() =>
          update.mutate(body, {
            onSuccess: () => {
              setIsConfirming(false);
              showToast({ tone: "success", message: text.saved, duration: 4000 });
            },
            onError: () => setIsConfirming(false),
          })
        }
      >
        <ul className="mb-2 flex flex-col gap-1">
          {changed.map((field) => (
            <li key={field}>
              {labels[field]}:{" "}
              <span className="timecode text-foreground">
                {shown(field, user[field])} → {shown(field, body[field] ?? null)}
              </span>
            </li>
          ))}
        </ul>
        {text.confirmBody}
      </ConfirmDialog>
    </form>
  );
}

/** M38 D: a user's storage (used of the quota, reconcile) and their per-user limits. */
export function UserLimits({ user }: { user: AdminUserDetail }) {
  const messages = useMessages();
  // A saved change gives the form fresh values (its drafts start from the overrides).
  const formKey = `${user.job_concurrency}-${user.video_concurrency}-${user.storage_quota_bytes}`;
  return (
    <Section id="user-limits" title={messages.user.limitsTitle}>
      <StorageUsage user={user} />
      <LimitsForm key={formKey} user={user} />
    </Section>
  );
}
