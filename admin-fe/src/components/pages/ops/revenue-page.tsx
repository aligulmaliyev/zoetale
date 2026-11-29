"use client";

import { BarChart } from "@/components/bar-chart";
import { CreditsOf } from "@/components/credits";
import { PageHeader, Section } from "@/components/page-header";
import { QueryBody } from "@/components/query-section";
import { StatTile } from "@/components/stat-tile";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useRevenue } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import type { RevenueRead } from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";

function Tiles({ data }: { data: RevenueRead }) {
  const text = useMessages().ops.revenue;
  const margin = Number(data.margin_month_usd);
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <StatTile label={text.mrr} value={formatUsd(data.mrr_usd)} />
      <StatTile label={text.arr} value={formatUsd(data.arr_usd)} />
      <StatTile
        label={text.activeSubscriptions}
        value={data.active_subscriptions}
        href="/subscriptions?status=active"
      />
      <StatTile label={text.arpu} value={formatUsd(data.arpu_usd)} />
      <StatTile label={text.newThisMonth} value={data.new_this_month} />
      <StatTile
        label={text.churnedThisMonth}
        value={data.churned_this_month}
        tone={data.churned_this_month > 0 ? "warning" : "default"}
      />
      <StatTile label={text.trialing} value={data.trialing} href="/subscriptions?status=trialing" />
      <StatTile
        label={text.pastDue}
        value={data.past_due}
        href="/subscriptions?status=past_due"
        tone={data.past_due > 0 ? "danger" : "default"}
      />
      <StatTile label={text.revenueMonth} value={formatUsd(data.revenue_month_usd)} />
      <StatTile label={text.costMonth} value={formatUsd(data.cost_month_usd)} />
      <StatTile
        label={text.marginMonth}
        value={formatUsd(data.margin_month_usd)}
        tone={margin < 0 ? "danger" : "default"}
      />
      <StatTile label={text.packRevenue} value={formatUsd(data.pack_revenue_month_usd)} />
    </div>
  );
}

export function RevenuePage() {
  const messages = useMessages();
  const text = messages.ops.revenue;
  const revenue = useRevenue();
  return (
    <>
      <PageHeader title={text.title} intro={text.intro} />
      <QueryBody query={revenue}>
        {(data) => (
          <>
            <Tiles data={data} />
            <Section id="revenue-months" title={text.monthsTitle}>
              <BarChart
                title={text.monthsTitle}
                labelHeading={text.month}
                valueHeading={text.revenueColumn}
                formatValue={(value) => formatUsd(value)}
                emptyText={text.empty}
                points={data.months.map((month) => ({
                  key: month.month,
                  label: month.month.slice(0, 7),
                  value: Number(month.revenue_usd),
                }))}
              />
              <Table label={text.monthsTitle} minWidth="min-w-[32rem]">
                <TableHead>
                  <Th>{text.month}</Th>
                  <Th className="text-right">{text.revenueColumn}</Th>
                  <Th className="text-right">{text.costColumn}</Th>
                  <Th className="text-right">{text.marginColumn}</Th>
                </TableHead>
                <tbody>
                  {[...data.months].reverse().map((month) => (
                    <Tr key={month.month}>
                      <Td className="timecode">{month.month.slice(0, 7)}</Td>
                      <Td className="timecode text-right">{formatUsd(month.revenue_usd)}</Td>
                      <Td className="timecode text-right">
                        {formatUsd(month.cost_usd)} <CreditsOf usd={month.cost_usd} />
                      </Td>
                      <Td
                        className={`timecode text-right ${Number(month.margin_usd) < 0 ? "text-danger" : ""}`}
                      >
                        {formatUsd(month.margin_usd)}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            </Section>
            <Section id="revenue-plans" title={text.byPlanTitle}>
              <p className="px-4 pt-3 text-xs text-muted">{text.perPlanNote}</p>
              <Table label={text.byPlanTitle} minWidth="min-w-[40rem]">
                <TableHead>
                  <Th>{messages.ops.plan}</Th>
                  <Th className="text-right">{text.subscriptions}</Th>
                  <Th className="text-right">{text.mrr}</Th>
                  <Th className="text-right">{text.revenueMonth}</Th>
                  <Th className="text-right">{text.costMonth}</Th>
                  <Th className="text-right">{text.marginMonth}</Th>
                </TableHead>
                <tbody>
                  {data.by_plan.map((plan) => (
                    <Tr key={plan.plan_code}>
                      <Td className="timecode">{plan.plan_code}</Td>
                      <Td className="timecode text-right">{plan.active_subscriptions}</Td>
                      <Td className="timecode text-right">{formatUsd(plan.mrr_usd)}</Td>
                      <Td className="timecode text-right">{formatUsd(plan.revenue_month_usd)}</Td>
                      <Td className="timecode text-right">{formatUsd(plan.cost_month_usd)}</Td>
                      <Td
                        className={`timecode text-right ${Number(plan.margin_month_usd) < 0 ? "text-danger" : ""}`}
                      >
                        {formatUsd(plan.margin_month_usd)}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            </Section>
          </>
        )}
      </QueryBody>
    </>
  );
}
