"use client";

import { Section } from "@/components/page-header";
import { StatTile } from "@/components/stat-tile";
import { Alert } from "@/components/ui/alert";
import { useMessages } from "@/i18n/locale-provider";
import type { DiskRead } from "@/lib/api-client";
import { formatBytes } from "@/lib/storage";

/** M49 (A): the banner while the storage disk is past DISK_WARN_PERCENT (nothing below). */
export function DiskBanner({ disk }: { disk: DiskRead }) {
  const text = useMessages().disk;
  if (disk.level === "ok") return null;
  const percent = Math.round(disk.used_percent);
  return disk.level === "critical" ? (
    <Alert tone="error" title={text.criticalTitle(percent)}>
      {text.criticalBody(formatBytes(disk.free_bytes))}
    </Alert>
  ) : (
    <Alert tone="warning" title={text.warningTitle(percent)}>
      {text.warningBody(formatBytes(disk.free_bytes), Math.round(disk.critical_percent))}
    </Alert>
  );
}

/** M49 (A): the storage disk, Zoetale's scratch space, and its database. */
export function DiskPanel({ disk, id }: { disk: DiskRead; id: string }) {
  const text = useMessages().disk;
  const tone =
    disk.level === "critical" ? "danger" : disk.level === "warning" ? "warning" : "default";
  return (
    <Section id={id} title={text.title}>
      <div className="grid grid-cols-2 gap-3 p-4 md:grid-cols-4">
        <StatTile label={text.used} value={`${Math.round(disk.used_percent)} %`} tone={tone} />
        <StatTile label={text.free} value={formatBytes(disk.free_bytes)} />
        <StatTile label={text.tmp} value={formatBytes(disk.tmp_bytes)} />
        <StatTile label={text.database} value={formatBytes(disk.database_bytes)} />
      </div>
      <p className="px-4 pb-4 text-xs text-muted">
        {text.summary(
          formatBytes(disk.used_bytes),
          formatBytes(disk.total_bytes),
          Math.round(disk.warn_percent),
          Math.round(disk.critical_percent),
        )}{" "}
        {disk.media_storage === "r2" ? text.mediaInR2 : text.mediaOnDisk}
      </p>
    </Section>
  );
}
