"use client";

import { CreditsOf } from "@/components/credits";
import { DiskBanner, DiskPanel } from "@/components/disk-panel";
import { ErrorState } from "@/components/error-state";
import Link from "next/link";

import { Loading } from "@/components/loading";
import { PageHeader, Section } from "@/components/page-header";
import { StatTile } from "@/components/stat-tile";
import { Badge } from "@/components/ui/badge";
import { INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useOverview } from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { EngineStatus, SpendLine } from "@/lib/api-client";
import { formatUsd } from "@/lib/money";

function providerName(provider: string, messages: Messages): string {
  return provider in messages.providers
    ? messages.providers[provider as keyof Messages["providers"]]
    : provider;
}

function SpendTable({
  title,
  id,
  lines,
  totalUsd,
}: {
  title: string;
  id: string;
  lines: SpendLine[];
  totalUsd: string;
}) {
  const messages = useMessages();
  const text = messages.overview;
  const sorted = [...lines].sort((a, b) => Number(b.cost_usd) - Number(a.cost_usd));
  return (
    <Section
      id={id}
      title={title}
      actions={
        <span className="timecode text-base font-semibold">
          {formatUsd(totalUsd)} <CreditsOf usd={totalUsd} />
        </span>
      }
    >
      {sorted.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">{text.noSpend}</p>
      ) : (
        <Table label={title} minWidth="min-w-[18rem]">
          <TableHead>
            <Th>{text.provider}</Th>
            <Th>{text.kind}</Th>
            <Th className="text-right">{text.amount}</Th>
          </TableHead>
          <tbody>
            {sorted.map((line) => (
              <Tr key={`${line.provider}-${line.kind}`}>
                <Td>{providerName(line.provider, messages)}</Td>
                <Td>{messages.costKinds[line.kind]}</Td>
                <Td className="timecode text-right">
                  {formatUsd(line.cost_usd)} <CreditsOf usd={line.cost_usd} />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

function EngineRow({ engine }: { engine: EngineStatus }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const text = messages.overview;
  return (
    <Tr>
      <Td className="font-medium whitespace-nowrap">{engine.label}</Td>
      <Td>
        <Badge tone={engine.is_configured ? "success" : "neutral"}>
          {engine.is_configured ? text.configured : text.notConfigured}
        </Badge>
      </Td>
      <Td className="timecode text-xs text-muted-strong">{engine.setting}</Td>
      <Td className="max-w-md text-xs">
        {engine.last_error ? (
          <div className="flex flex-col gap-0.5">
            <span className="break-words text-danger-strong">{engine.last_error}</span>
            {engine.last_error_at && (
              <span className="text-faint">{formatDateTime(engine.last_error_at, locale)}</span>
            )}
          </div>
        ) : (
          <span className="text-muted">{text.noErrors}</span>
        )}
      </Td>
    </Tr>
  );
}

export function OverviewPage() {
  const messages = useMessages();
  const text = messages.overview;
  const overview = useOverview();

  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      {overview.error && (
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={overview.error}
            onRetry={() => void overview.refetch()}
            isRetrying={overview.isFetching}
          />
        </div>
      )}
      {!overview.data ? (
        !overview.error && <Loading />
      ) : (
        <>
          <DiskBanner disk={overview.data.disk} />
          <section aria-label={text.usersTitle} className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile label={text.usersTotal} value={overview.data.users_total} href="/users" />
            <StatTile label={text.usersActive} value={overview.data.users_active_7_days} />
            <StatTile
              label={`${text.rendersTitle} · ${text.renders7}`}
              value={overview.data.renders_7_days}
            />
            <StatTile
              label={`${text.rendersTitle} · ${text.renders30}`}
              value={overview.data.renders_30_days}
            />
            <StatTile label={text.jobsQueued} value={overview.data.jobs_queued} href="/jobs" />
            <StatTile label={text.jobsRunning} value={overview.data.jobs_running} href="/jobs" />
            <StatTile
              label={text.jobsFailed}
              value={overview.data.jobs_failed_24_hours}
              href="/jobs?state=failed"
              tone={overview.data.jobs_failed_24_hours > 0 ? "danger" : "default"}
            />
            <StatTile
              label={text.waitlistPending}
              value={overview.data.waitlist_pending}
              href="/access"
              tone={overview.data.waitlist_pending > 0 ? "warning" : "default"}
            />
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            <SpendTable
              id="spend-today"
              title={text.spendTodayTitle}
              lines={overview.data.spend_today}
              totalUsd={overview.data.spend_today_usd}
            />
            <SpendTable
              id="spend-month"
              title={text.spendMonthTitle}
              lines={overview.data.spend_month}
              totalUsd={overview.data.spend_month_usd}
            />
          </div>
          <p className="-mt-3 text-sm">
            <Link href="/costs" className={INLINE_LINK_CLASSES}>
              {text.viewCosts}
            </Link>
          </p>

          <DiskPanel id="disk" disk={overview.data.disk} />

          <Section
            id="engines"
            title={text.enginesTitle}
            actions={
              <Link href="/jobs?state=failed" className={`text-sm ${INLINE_LINK_CLASSES}`}>
                {text.viewFailedJobs}
              </Link>
            }
          >
            <Table label={text.enginesTitle}>
              <TableHead>
                <Th>{text.engine}</Th>
                <Th>{text.status}</Th>
                <Th>{text.setting}</Th>
                <Th>{text.lastError}</Th>
              </TableHead>
              <tbody>
                {overview.data.engines.map((engine) => (
                  <EngineRow key={engine.engine} engine={engine} />
                ))}
              </tbody>
            </Table>
          </Section>
        </>
      )}
    </>
  );
}
