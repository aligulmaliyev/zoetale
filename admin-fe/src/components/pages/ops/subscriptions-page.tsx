"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { SubscriptionStatusBadge } from "@/components/ops-badges";
import { PageHeader } from "@/components/page-header";
import { Pager } from "@/components/pager";
import { QueryBody } from "@/components/query-section";
import { buttonClasses, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useCatalog, useSubscriptions } from "@/hooks/use-admin-ops";
import { formatDate } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { csvUrl, type SubscriptionStatus } from "@/lib/admin-ops";
import { queryString } from "@/lib/api-client";
import { formatUsd } from "@/lib/money";

const STATUSES: readonly SubscriptionStatus[] = [
  "trialing",
  "active",
  "past_due",
  "paused",
  "canceled",
];

function toStatus(value: string | null): SubscriptionStatus | null {
  return STATUSES.find((status) => status === value) ?? null;
}

export function SubscriptionsPage() {
  const messages = useMessages();
  const text = messages.ops.subscriptions;
  const { locale } = useLocale();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters = {
    plan: params.get("plan"),
    status: toStatus(params.get("status")),
    offset: Math.max(0, Number(params.get("offset")) || 0),
  };
  const subscriptions = useSubscriptions(filters);
  const catalog = useCatalog();

  function go(next: Partial<typeof filters>) {
    const merged = { ...filters, offset: 0, ...next };
    router.replace(
      `${pathname}${queryString({ plan: merged.plan, status: merged.status, offset: merged.offset || null })}`,
    );
  }

  return (
    <>
      <PageHeader
        title={text.title}
        intro={text.intro}
        actions={
          <a
            href={csvUrl("/admin/subscriptions.csv", {
              plan: filters.plan,
              status: filters.status,
            })}
            className={buttonClasses("secondary", "sm")}
          >
            {messages.ops.csv}
          </a>
        }
      />
      <div className="flex flex-wrap gap-3">
        <select
          aria-label={messages.ops.plan}
          value={filters.plan ?? ""}
          onChange={(event) => go({ plan: event.target.value || null })}
          className={`${INPUT_CLASSES} w-44`}
        >
          <option value="">{messages.ops.anyPlan}</option>
          {catalog.data?.plans.map((plan) => (
            <option key={plan.id} value={plan.code}>
              {plan.code}
            </option>
          ))}
        </select>
        <select
          aria-label={messages.ops.status}
          value={filters.status ?? ""}
          onChange={(event) => go({ status: toStatus(event.target.value) })}
          className={`${INPUT_CLASSES} w-44`}
        >
          <option value="">{messages.ops.anyStatus}</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {messages.ops.subscriptionStatuses[status]}
            </option>
          ))}
        </select>
      </div>
      <QueryBody query={subscriptions}>
        {(data) =>
          data.subscriptions.length === 0 ? (
            <EmptyState body={text.empty} />
          ) : (
            <Card aria-busy={subscriptions.isFetching || undefined}>
              <Table label={text.title} minWidth="min-w-[56rem]">
                <TableHead>
                  <Th>{messages.ops.user}</Th>
                  <Th>{messages.ops.plan}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th className="text-right">{messages.ops.amount}</Th>
                  <Th>{text.period}</Th>
                  <Th>{messages.ops.provider}</Th>
                </TableHead>
                <tbody>
                  {data.subscriptions.map((row) => (
                    <Tr key={row.id}>
                      <Td className="max-w-64">
                        <Link
                          href={`/subscriptions/${row.id}`}
                          className={`block truncate font-medium ${INLINE_LINK_CLASSES}`}
                        >
                          {row.email ?? row.user_id}
                        </Link>
                      </Td>
                      <Td>
                        <span className="timecode">{row.plan_code}</span>
                        {row.scheduled_plan_code && (
                          <span className="block text-xs text-muted">
                            {text.scheduled(row.scheduled_plan_code)}
                          </span>
                        )}
                      </Td>
                      <Td>
                        <SubscriptionStatusBadge status={row.status} />
                        {row.cancel_at_period_end && (
                          <span className="block text-xs text-muted">{text.cancelsAtEnd}</span>
                        )}
                      </Td>
                      <Td className="timecode text-right whitespace-nowrap">
                        {formatUsd(row.amount_usd)} · {messages.ops.intervals[row.interval]}
                      </Td>
                      <Td className="whitespace-nowrap text-muted-strong">
                        {text.periodRange(
                          formatDate(row.current_period_start, locale),
                          formatDate(row.current_period_end, locale),
                        )}
                      </Td>
                      <Td className="timecode">{row.provider}</Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pager
                offset={data.offset}
                limit={data.limit}
                total={data.total}
                shown={data.subscriptions.length}
                isLoading={subscriptions.isFetching}
                onChange={(next) =>
                  go({ offset: next, plan: filters.plan, status: filters.status })
                }
              />
            </Card>
          )
        }
      </QueryBody>
    </>
  );
}
