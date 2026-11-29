"use client";

import { BarChart } from "@/components/bar-chart";
import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { StatTile } from "@/components/stat-tile";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useAnalytics } from "@/hooks/use-admin-ops";
import { formatDay } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { AnalyticsRead } from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";
import { formatPercent } from "@/lib/ops";

function Analytics({ data }: { data: AnalyticsRead }) {
  const messages = useMessages();
  const text = messages.ops.analytics;
  const { locale } = useLocale();
  const first = data.funnel[0]?.users ?? 0;
  const label = (value: string) =>
    value in messages.formats ? messages.formats[value as keyof typeof messages.formats] : value;
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile label={text.costPerVideo} value={formatUsd(data.cost_per_video_usd)} />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Section id="analytics-signups" title={text.signupsTitle}>
          <BarChart
            title={text.signupsTitle}
            labelHeading={messages.costs.day}
            valueHeading={text.users}
            emptyText={messages.ops.content.empty}
            points={data.signups.map((day) => ({
              key: day.day,
              label: formatDay(day.day, locale),
              value: day.count,
            }))}
          />
        </Section>
        <Section id="analytics-renders" title={text.rendersTitle}>
          <BarChart
            title={text.rendersTitle}
            labelHeading={messages.costs.day}
            valueHeading={text.rendersTitle}
            emptyText={messages.ops.content.empty}
            points={data.renders.map((day) => ({
              key: day.day,
              label: formatDay(day.day, locale),
              value: day.count,
            }))}
          />
        </Section>
      </div>
      <Section id="analytics-funnel" title={text.funnelTitle}>
        <ol className="flex flex-col gap-3 p-4">
          {data.funnel.map((step) => {
            const share = first > 0 ? step.users / first : 0;
            return (
              <li
                key={step.step}
                className="grid grid-cols-[minmax(0,12rem)_minmax(0,1fr)_6rem] items-center gap-3 text-sm"
              >
                <span>{text.funnel[step.step]}</span>
                <span aria-hidden="true" className="h-2 rounded-full bg-surface-subtle">
                  <span
                    className="block h-2 rounded-full bg-info"
                    style={{ width: `${share * 100}%` }}
                  />
                </span>
                <span className="timecode text-right">
                  {step.users} · {formatPercent(share)}
                </span>
              </li>
            );
          })}
        </ol>
      </Section>
      <div className="grid gap-6 lg:grid-cols-3">
        <Section id="analytics-weekly" title={text.weeklyTitle}>
          <Table label={text.weeklyTitle} minWidth="min-w-[14rem]">
            <TableHead>
              <Th>{text.week}</Th>
              <Th className="text-right">{text.users}</Th>
            </TableHead>
            <tbody>
              {[...data.weekly_active].reverse().map((week) => (
                <Tr key={week.week}>
                  <Td className="timecode">{formatDay(week.week, locale)}</Td>
                  <Td className="timecode text-right">{week.count}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </Section>
        <Section id="analytics-languages" title={text.languagesTitle}>
          <Table label={text.languagesTitle} minWidth="min-w-[14rem]">
            <TableHead>
              <Th>{text.languagesTitle}</Th>
              <Th className="text-right">{text.projects}</Th>
            </TableHead>
            <tbody>
              {data.languages.map((row) => (
                <Tr key={row.label}>
                  <Td className="timecode">{row.label}</Td>
                  <Td className="timecode text-right">{row.count}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </Section>
        <Section id="analytics-formats" title={text.formatsTitle}>
          <Table label={text.formatsTitle} minWidth="min-w-[14rem]">
            <TableHead>
              <Th>{text.formatsTitle}</Th>
              <Th className="text-right">{text.projects}</Th>
            </TableHead>
            <tbody>
              {data.formats.map((row) => (
                <Tr key={row.label}>
                  <Td>{label(row.label)}</Td>
                  <Td className="timecode text-right">{row.count}</Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        </Section>
      </div>
    </>
  );
}

export function AnalyticsPage() {
  const text = useMessages().ops.analytics;
  const analytics = useAnalytics();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={analytics}>{(data) => <Analytics data={data} />}</QueryBody>
    </>
  );
}
