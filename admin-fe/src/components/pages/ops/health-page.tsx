"use client";

import Link from "next/link";

import { BarChart } from "@/components/bar-chart";
import { DiskBanner, DiskPanel } from "@/components/disk-panel";
import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useOpsHealth } from "@/hooks/use-admin-ops";
import { formatDateTime, formatDuration } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { OpsHealthRead } from "@/lib/admin-ops";
import { formatPercent } from "@/lib/ops";
import { formatBytes } from "@/lib/storage";

function Health({ data }: { data: OpsHealthRead }) {
  const messages = useMessages();
  const text = messages.ops.health;
  const { locale } = useLocale();
  return (
    <>
      <p className="text-xs text-muted">
        {text.checkedAt(formatDateTime(data.checked_at, locale))}
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label={text.queued} value={data.jobs_queued} href="/jobs" />
        <StatTile label={text.running} value={data.jobs_running} href="/jobs" />
        <StatTile
          label={text.failed}
          value={formatPercent(data.failure_rate)}
          tone={data.failure_rate > 0.1 ? "danger" : "default"}
        />
        <StatTile
          label={text.runpodObjects}
          value={data.runpod_objects === null ? text.notSetUp : data.runpod_objects}
        />
      </div>
      <DiskBanner disk={data.disk} />
      <DiskPanel id="health-disk" disk={data.disk} />
      <Section id="health-hours" title={text.hoursTitle}>
        <BarChart
          title={text.hoursTitle}
          labelHeading={text.hour}
          valueHeading={text.jobs}
          emptyText={text.emptyQueue}
          points={data.hours.map((hour) => ({
            key: hour.hour,
            label: hour.hour.slice(11, 16),
            value: hour.succeeded + hour.failed,
          }))}
        />
        <p className="px-4 pb-4 text-xs text-muted">
          {text.failureRate(formatPercent(data.failure_rate))}
        </p>
      </Section>
      <div className="grid gap-6 lg:grid-cols-2">
        <Section id="health-queue" title={text.queueTitle}>
          {data.queue.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.emptyQueue}</p>
          ) : (
            <Table label={text.queueTitle} minWidth="min-w-[24rem]">
              <TableHead>
                <Th>{text.jobType}</Th>
                <Th className="text-right">{text.queued}</Th>
                <Th className="text-right">{text.running}</Th>
              </TableHead>
              <tbody>
                {data.queue.map((row) => (
                  <Tr key={row.job_type}>
                    <Td className="timecode">{row.job_type}</Td>
                    <Td className="timecode text-right">{row.queued}</Td>
                    <Td className="timecode text-right">{row.running}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
        <Section id="health-workers" title={text.workersTitle}>
          {data.workers.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.noWorkers}</p>
          ) : (
            <Table label={text.workersTitle} minWidth="min-w-[28rem]">
              <TableHead>
                <Th>{text.worker}</Th>
                <Th className="text-right">{text.running}</Th>
                <Th>{text.lastSeen}</Th>
              </TableHead>
              <tbody>
                {data.workers.map((worker) => (
                  <Tr key={worker.worker_id}>
                    <Td className="timecode text-xs">{worker.hostname}</Td>
                    <Td className="timecode text-right">{worker.running_jobs}</Td>
                    <Td className="whitespace-nowrap">
                      <Badge tone={worker.is_stale ? "danger" : "success"}>
                        {worker.is_stale ? text.stale : text.alive}
                      </Badge>{" "}
                      <span className="text-xs text-muted">
                        {formatDateTime(worker.last_seen_at, locale)}
                      </span>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
        <Section id="health-errors" title={text.errorsTitle}>
          {data.errors.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.noErrors}</p>
          ) : (
            <Table label={text.errorsTitle} minWidth="min-w-[32rem]">
              <TableHead>
                <Th>{text.code}</Th>
                <Th className="text-right">{text.count}</Th>
                <Th>{text.requestIds}</Th>
              </TableHead>
              <tbody>
                {data.errors.map((row) => (
                  <Tr key={`${row.code}-${row.status}`}>
                    <Td className="timecode">
                      {row.status} {row.code}
                    </Td>
                    <Td className="timecode text-right">{row.count}</Td>
                    <Td className="timecode text-xs break-all text-muted">
                      {row.request_ids.slice(0, 3).join(", ")}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
        <Section id="health-failures" title={text.failuresTitle}>
          {data.failures_by_type.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.noErrors}</p>
          ) : (
            <Table label={text.failuresTitle} minWidth="min-w-[20rem]">
              <TableHead>
                <Th>{text.jobType}</Th>
                <Th className="text-right">{text.count}</Th>
              </TableHead>
              <tbody>
                {data.failures_by_type.map((row) => (
                  <Tr key={row.job_type}>
                    <Td className="timecode">
                      <Link
                        href={`/jobs?state=failed&job_type=${row.job_type}`}
                        className={INLINE_LINK_CLASSES}
                      >
                        {row.job_type}
                      </Link>
                    </Td>
                    <Td className="timecode text-right">{row.count}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
        <Section id="health-slowest" title={text.slowestTitle}>
          {data.slowest.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">{text.emptyQueue}</p>
          ) : (
            <Table label={text.slowestTitle} minWidth="min-w-[28rem]">
              <TableHead>
                <Th>{text.jobType}</Th>
                <Th>{messages.ops.user}</Th>
                <Th className="text-right">{text.duration}</Th>
              </TableHead>
              <tbody>
                {data.slowest.map((row) => (
                  <Tr key={row.id}>
                    <Td className="timecode">{row.job_type}</Td>
                    <Td className="text-xs">{row.owner_email ?? "—"}</Td>
                    <Td className="timecode text-right">{formatDuration(row.seconds * 1000)}</Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Section>
        <Section id="health-storage" title={text.storageTitle}>
          <dl className="grid grid-cols-2 gap-4 p-4">
            <div>
              <dt className="slate">{text.storageTotal}</dt>
              <dd className="timecode">{formatBytes(data.storage_total_bytes)}</dd>
            </div>
            <div>
              <dt className="slate">{text.database}</dt>
              <dd className="timecode">{formatBytes(data.database_bytes)}</dd>
            </div>
          </dl>
          <Table label={text.storageTitle} minWidth="min-w-[20rem]">
            <TableHead>
              <Th>{messages.ops.user}</Th>
              <Th className="text-right">{text.storageTotal}</Th>
            </TableHead>
            <tbody>
              {data.storage_top.map((row) => (
                <Tr key={row.user_id}>
                  <Td className="max-w-56">
                    <Link
                      href={`/users/${row.user_id}`}
                      className={`block truncate ${INLINE_LINK_CLASSES}`}
                    >
                      {row.email ?? row.user_id}
                    </Link>
                  </Td>
                  <Td className="timecode text-right">{formatBytes(row.bytes)}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </Section>
      </div>
      <Section id="health-engines" title={text.enginesTitle}>
        <Table label={text.enginesTitle} minWidth="min-w-[40rem]">
          <TableHead>
            <Th>{text.enginesTitle}</Th>
            <Th>{messages.ops.status}</Th>
            <Th>{text.lastError}</Th>
          </TableHead>
          <tbody>
            {data.engines.map((engine) => (
              <Tr key={engine.engine}>
                <Td>
                  {engine.label}
                  <span className="timecode block text-xs text-muted">{engine.setting}</span>
                </Td>
                <Td>
                  <Badge tone={engine.is_configured ? "success" : "neutral"}>
                    {engine.is_configured ? text.alive : text.notSetUp}
                  </Badge>
                </Td>
                <Td className="text-xs">
                  {engine.last_error ? (
                    <>
                      <span className="text-danger">{engine.last_error}</span>
                      {engine.last_error_at && (
                        <span className="block text-muted">
                          {formatDateTime(engine.last_error_at, locale)}
                        </span>
                      )}
                    </>
                  ) : (
                    "—"
                  )}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      </Section>
    </>
  );
}

export function HealthPage() {
  const text = useMessages().ops.health;
  const health = useOpsHealth();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={health}>{(data) => <Health data={data} />}</QueryBody>
    </>
  );
}
