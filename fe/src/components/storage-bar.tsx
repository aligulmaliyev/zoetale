"use client";

import { ErrorAlert } from "@/components/ui/alert";
import { Spinner } from "@/components/ui/spinner";
import { useStorage } from "@/hooks/use-account";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { StorageRead } from "@/lib/api-client";
import { formatBytes } from "@/lib/export";

/** The share of the quota in use, 0–100 (whole percent, never above 100). */
export function storagePercent(storage: Pick<StorageRead, "used_bytes" | "limit_bytes">): number {
  if (storage.limit_bytes <= 0) {
    return storage.used_bytes > 0 ? 100 : 0;
  }
  return Math.min(100, Math.round((storage.used_bytes / storage.limit_bytes) * 100));
}

/** Storage used against the quota: a bar, "2.1 GB of 10.0 GB used", the percent, and when it
 * was counted. */
export function StorageBar() {
  const messages = useMessages();
  const text = messages.storage;
  const { locale } = useLocale();
  const storage = useStorage();

  if (storage.error) {
    return <ErrorAlert error={storage.error} />;
  }
  if (!storage.data) {
    return <Spinner />;
  }
  const data = storage.data;
  const percent = storagePercent(data);
  const isFull = data.limit_bytes > 0 && data.used_bytes >= data.limit_bytes;
  const used = text.used(formatBytes(data.used_bytes), formatBytes(data.limit_bytes));

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="timecode text-sm font-medium">{used}</span>
        <span className="timecode text-xs text-muted">{text.percent(percent)}</span>
      </div>
      <div
        role="meter"
        aria-label={text.label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={used}
        className="h-2 w-full overflow-hidden rounded-pill bg-surface-subtle"
      >
        <div
          className={`h-full rounded-pill ${isFull ? "bg-danger" : percent >= 90 ? "bg-accent" : "bg-primary"}`}
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="text-xs text-muted">
        {data.reconciled_at
          ? text.counted(formatDateTime(data.reconciled_at, locale))
          : text.notCounted}
        {data.is_stale && ` ${text.stale}`}
      </p>
      {isFull && <p className="text-sm text-danger-strong">{text.full}</p>}
    </div>
  );
}
