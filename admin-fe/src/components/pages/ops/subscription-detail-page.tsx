"use client";

import Link from "next/link";
import { useState } from "react";

import { SubscriptionStatusBadge, TransactionStatusBadge } from "@/components/ops-badges";
import { PageHeader, Section } from "@/components/page-header";
import { Detail, QueryBody } from "@/components/query-section";
import { Badge } from "@/components/ui/badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useCatalog, useSubscription, useSubscriptionAction } from "@/hooks/use-admin-ops";
import { formatDate, formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  renewFakeSubscription,
  type AdminSubscriptionDetail,
  type SubscriptionAction,
} from "@/lib/admin-ops";
import { formatUsd } from "@/lib/money";
import { useMutation, useQueryClient } from "@tanstack/react-query";

/** The actions a subscription in this state can take (the server checks again). */
export function availableActions(subscription: {
  status: AdminSubscriptionDetail["status"];
  cancel_at_period_end: boolean;
}): SubscriptionAction[] {
  if (subscription.status === "canceled") return [];
  if (subscription.status === "paused") return ["unpause", "cancel_now"];
  const actions: SubscriptionAction[] = ["change_plan"];
  actions.push(subscription.cancel_at_period_end ? "resume" : "cancel_at_period_end");
  actions.push("cancel_now", "pause", "extend");
  return actions;
}

function Actions({ subscription }: { subscription: AdminSubscriptionDetail }) {
  const messages = useMessages();
  const text = messages.ops.subscriptions;
  const { showToast } = useToast();
  const catalog = useCatalog();
  const act = useSubscriptionAction(subscription.id);
  const queryClient = useQueryClient();
  const renew = useMutation({
    mutationFn: () => renewFakeSubscription(subscription.id, "succeeds"),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops"] });
      showToast({ tone: "success", message: text.renewed, duration: 4000 });
    },
  });
  const [pending, setPending] = useState<SubscriptionAction | null>(null);
  const [priceId, setPriceId] = useState("");
  const [days, setDays] = useState("7");
  const actions = availableActions(subscription);
  const prices = (catalog.data?.plans ?? []).flatMap((plan) =>
    plan.prices
      .filter((price) => price.is_active)
      .map((price) => ({
        id: price.id,
        label: `${plan.code} · ${messages.ops.intervals[price.interval]} · ${formatUsd(price.amount_usd)}`,
      })),
  );
  const labels: Record<SubscriptionAction, string> = {
    change_plan: text.changePlan,
    cancel_at_period_end: text.cancelAtEnd,
    cancel_now: text.cancelNow,
    resume: text.resume,
    pause: text.pause,
    unpause: text.unpause,
    extend: text.extend,
  };

  function confirm() {
    if (!pending) return;
    act.mutate(
      {
        action: pending,
        plan_price_id: pending === "change_plan" ? priceId : null,
        days: pending === "extend" ? Number(days) : null,
      },
      {
        onSuccess: () => {
          setPending(null);
          showToast({ tone: "success", message: text.done, duration: 4000 });
        },
        onError: () => setPending(null),
      },
    );
  }

  return (
    <Section id="subscription-actions" title={text.actionsTitle}>
      <div className="flex flex-col gap-4 p-4">
        {actions.includes("change_plan") && (
          <div className="flex flex-wrap items-end gap-2">
            <select
              aria-label={text.newPrice}
              value={priceId}
              onChange={(event) => setPriceId(event.target.value)}
              className={`${INPUT_CLASSES} min-w-56 flex-1`}
            >
              <option value="">{text.choosePrice}</option>
              {prices.map((price) => (
                <option key={price.id} value={price.id}>
                  {price.label}
                </option>
              ))}
            </select>
            <Button size="sm" disabled={priceId === ""} onClick={() => setPending("change_plan")}>
              {text.changePlan}
            </Button>
          </div>
        )}
        {actions.includes("extend") && (
          <div className="flex flex-wrap items-end gap-2">
            <input
              type="number"
              min={1}
              max={90}
              aria-label={text.days}
              value={days}
              onChange={(event) => setDays(event.target.value)}
              className={`${INPUT_CLASSES} w-24`}
            />
            <Button
              size="sm"
              disabled={!(Number(days) >= 1 && Number(days) <= 90)}
              onClick={() => setPending("extend")}
            >
              {text.extend}
            </Button>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {actions
            .filter((action) => action !== "change_plan" && action !== "extend")
            .map((action) => (
              <Button
                key={action}
                size="sm"
                variant={action === "cancel_now" ? "danger" : "secondary"}
                onClick={() => setPending(action)}
              >
                {labels[action]}
              </Button>
            ))}
          {subscription.can_renew && subscription.status !== "canceled" && (
            <Button
              size="sm"
              variant="ghost"
              isLoading={renew.isPending}
              onClick={() => renew.mutate()}
            >
              <Icon name="refresh" className="size-4" />
              {text.renewFake}
            </Button>
          )}
        </div>
        {act.error && <ErrorAlert error={act.error} onDismiss={() => act.reset()} />}
        {renew.error && <ErrorAlert error={renew.error} onDismiss={() => renew.reset()} />}
      </div>
      <ConfirmDialog
        isOpen={pending !== null}
        title={text.confirmTitle}
        confirmLabel={pending ? labels[pending] : ""}
        confirmVariant={pending === "cancel_now" ? "danger" : "primary"}
        isConfirming={act.isPending}
        onConfirm={confirm}
        onCancel={() => setPending(null)}
      >
        {pending ? text.confirmBodies[pending] : null}
      </ConfirmDialog>
    </Section>
  );
}

function Detailed({ data }: { data: AdminSubscriptionDetail }) {
  const messages = useMessages();
  const text = messages.ops.subscriptions;
  const { locale } = useLocale();
  return (
    <>
      <PageHeader
        eyebrow={
          <Link href="/subscriptions" className={INLINE_LINK_CLASSES}>
            {text.back}
          </Link>
        }
        title={data.email ?? data.user_id}
        intro={text.detailTitle}
        actions={<SubscriptionStatusBadge status={data.status} />}
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Section id="subscription" title={text.detailTitle}>
            <dl className="grid gap-4 p-4 sm:grid-cols-2 xl:grid-cols-3">
              <Detail label={messages.ops.user}>
                <Link href={`/users/${data.user_id}`} className={INLINE_LINK_CLASSES}>
                  {data.email ?? data.user_id}
                </Link>
              </Detail>
              <Detail label={messages.ops.plan}>
                <span className="timecode">{data.plan_code}</span>
                {data.scheduled_plan_code && (
                  <span className="block text-xs text-muted">
                    {text.scheduled(data.scheduled_plan_code)}
                  </span>
                )}
              </Detail>
              <Detail label={messages.ops.amount}>
                <span className="timecode">
                  {formatUsd(data.amount_usd)} · {messages.ops.intervals[data.interval]}
                </span>
              </Detail>
              <Detail label={text.period}>
                {text.periodRange(
                  formatDate(data.current_period_start, locale),
                  formatDate(data.current_period_end, locale),
                )}
                {data.cancel_at_period_end && (
                  <span className="block text-xs text-muted">{text.cancelsAtEnd}</span>
                )}
              </Detail>
              <Detail label={messages.ops.provider}>
                <span className="timecode">{data.provider}</span>
              </Detail>
              <Detail label={text.externalId}>
                <span className="timecode text-xs break-all">{data.external_id}</span>
              </Detail>
            </dl>
          </Section>
          <Section id="subscription-transactions" title={text.transactionsTitle}>
            {data.transactions.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.noTransactions}</p>
            ) : (
              <Table label={text.transactionsTitle} minWidth="min-w-[32rem]">
                <TableHead>
                  <Th>{messages.ops.transactions.billed}</Th>
                  <Th className="text-right">{messages.ops.amount}</Th>
                  <Th>{messages.ops.status}</Th>
                </TableHead>
                <tbody>
                  {data.transactions.map((row) => (
                    <Tr key={row.id}>
                      <Td className="whitespace-nowrap">{formatDateTime(row.billed_at, locale)}</Td>
                      <Td className="timecode text-right">{formatUsd(row.amount_usd)}</Td>
                      <Td>
                        <TransactionStatusBadge status={row.status} />
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Section>
          <Section id="subscription-events" title={text.eventsTitle}>
            {data.events.length === 0 ? (
              <p className="px-4 py-6 text-sm text-muted">{text.noEvents}</p>
            ) : (
              <Table label={text.eventsTitle} minWidth="min-w-[36rem]">
                <TableHead>
                  <Th>{messages.ops.created}</Th>
                  <Th>{text.eventType}</Th>
                  <Th>{messages.ops.status}</Th>
                </TableHead>
                <tbody>
                  {data.events.map((event) => (
                    <Tr key={event.id}>
                      <Td className="whitespace-nowrap">
                        {formatDateTime(event.created_at, locale)}
                      </Td>
                      <Td className="timecode">{event.event_type}</Td>
                      <Td>
                        {event.error_message ? (
                          <span className="text-danger">{event.error_message}</span>
                        ) : (
                          <Badge tone={event.processed_at ? "success" : "warning"}>
                            {event.processed_at ? text.processed : text.pending}
                          </Badge>
                        )}
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
            )}
          </Section>
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <Actions subscription={data} />
        </div>
      </div>
    </>
  );
}

export function SubscriptionDetailPage({ subscriptionId }: { subscriptionId: string }) {
  const subscription = useSubscription(subscriptionId);
  return <QueryBody query={subscription}>{(data) => <Detailed data={data} />}</QueryBody>;
}
