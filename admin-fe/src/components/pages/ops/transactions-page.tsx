"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { TransactionStatusBadge } from "@/components/ops-badges";
import { PageHeader } from "@/components/page-header";
import { Pager } from "@/components/pager";
import { QueryBody } from "@/components/query-section";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { useRefund, useTransactions } from "@/hooks/use-admin-ops";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  csvUrl,
  transactionParams,
  type AdminTransactionRow,
  type TransactionFilters,
  type TransactionKind,
  type TransactionStatus,
} from "@/lib/admin-ops";
import { queryString } from "@/lib/api-client";
import { formatUsd } from "@/lib/money";

const KINDS: readonly TransactionKind[] = ["subscription", "credit_pack"];
const STATUSES: readonly TransactionStatus[] = [
  "completed",
  "failed",
  "refunded",
  "partially_refunded",
];
const SEARCH_DELAY_MS = 300;

/** What can still be refunded: the amount less what was refunded already. */
export function refundableUsd(
  row: Pick<AdminTransactionRow, "amount_usd" | "refunded_usd">,
): number {
  return Math.max(0, Math.round((Number(row.amount_usd) - Number(row.refunded_usd)) * 100) / 100);
}

function filtersFrom(params: URLSearchParams): TransactionFilters {
  return {
    kind: KINDS.find((kind) => kind === params.get("kind")) ?? null,
    status: STATUSES.find((status) => status === params.get("status")) ?? null,
    email: params.get("email") ?? "",
    dateFrom: params.get("date_from") ?? "",
    dateTo: params.get("date_to") ?? "",
    offset: Math.max(0, Number(params.get("offset")) || 0),
  };
}

export function TransactionsPage() {
  const messages = useMessages();
  const text = messages.ops.transactions;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters = filtersFrom(params);
  const [email, setEmail] = useState(filters.email);
  const transactions = useTransactions(filters);
  const refund = useRefund();
  const [refunding, setRefunding] = useState<AdminTransactionRow | null>(null);
  const [amount, setAmount] = useState("");

  function go(next: Partial<TransactionFilters>) {
    const merged = { ...filters, offset: 0, ...next };
    router.replace(
      `${pathname}${queryString({ ...transactionParams(merged), offset: merged.offset || null })}`,
    );
  }

  useEffect(() => {
    if (email.trim() === filters.email) return;
    const timer = window.setTimeout(() => go({ email: email.trim() }), SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [email]);

  return (
    <>
      <PageHeader
        title={text.title}
        intro={text.intro}
        actions={
          <a
            href={csvUrl("/admin/transactions.csv", transactionParams(filters))}
            className={buttonClasses("secondary", "sm")}
          >
            {messages.ops.csv}
          </a>
        }
      />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <input
          type="search"
          aria-label={text.searchEmail}
          placeholder={text.searchEmail}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          className={INPUT_CLASSES}
        />
        <select
          aria-label={text.kind}
          value={filters.kind ?? ""}
          onChange={(event) =>
            go({ kind: KINDS.find((kind) => kind === event.target.value) ?? null })
          }
          className={INPUT_CLASSES}
        >
          <option value="">{messages.ops.anyKind}</option>
          {KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {messages.ops.transactionKinds[kind]}
            </option>
          ))}
        </select>
        <select
          aria-label={messages.ops.status}
          value={filters.status ?? ""}
          onChange={(event) =>
            go({ status: STATUSES.find((status) => status === event.target.value) ?? null })
          }
          className={INPUT_CLASSES}
        >
          <option value="">{messages.ops.anyStatus}</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {messages.ops.transactionStatuses[status]}
            </option>
          ))}
        </select>
        <input
          type="date"
          aria-label={messages.ops.from}
          value={filters.dateFrom}
          onChange={(event) => go({ dateFrom: event.target.value })}
          className={INPUT_CLASSES}
        />
        <input
          type="date"
          aria-label={messages.ops.to}
          value={filters.dateTo}
          onChange={(event) => go({ dateTo: event.target.value })}
          className={INPUT_CLASSES}
        />
      </div>
      {refund.error && <ErrorAlert error={refund.error} onDismiss={() => refund.reset()} />}
      <QueryBody query={transactions}>
        {(data) =>
          data.transactions.length === 0 ? (
            <EmptyState body={text.empty} />
          ) : (
            <Card aria-busy={transactions.isFetching || undefined}>
              <Table label={text.title} minWidth="min-w-[64rem]">
                <TableHead>
                  <Th>{text.billed}</Th>
                  <Th>{messages.ops.user}</Th>
                  <Th>{text.kind}</Th>
                  <Th>{text.item}</Th>
                  <Th className="text-right">{messages.ops.amount}</Th>
                  <Th className="text-right">{text.refunded}</Th>
                  <Th>{messages.ops.status}</Th>
                  <Th>
                    <span className="sr-only">{messages.ops.actions}</span>
                  </Th>
                </TableHead>
                <tbody>
                  {data.transactions.map((row) => (
                    <Tr key={row.id}>
                      <Td className="whitespace-nowrap text-muted-strong">
                        {formatDateTime(row.billed_at, locale)}
                      </Td>
                      <Td className="max-w-56">
                        <Link
                          href={`/users/${row.user_id}`}
                          className={`block truncate ${INLINE_LINK_CLASSES}`}
                        >
                          {row.email ?? row.user_id}
                        </Link>
                      </Td>
                      <Td>{messages.ops.transactionKinds[row.kind]}</Td>
                      <Td className="timecode">
                        {row.item_code ?? "—"}
                        {row.credits !== null && (
                          <span className="block text-xs text-muted">{row.credits}</span>
                        )}
                      </Td>
                      <Td className="timecode text-right">{formatUsd(row.amount_usd)}</Td>
                      <Td className="timecode text-right">
                        {Number(row.refunded_usd) > 0 ? formatUsd(row.refunded_usd) : "—"}
                      </Td>
                      <Td>
                        <TransactionStatusBadge status={row.status} />
                        {row.refund_requested_at && row.status === "completed" && (
                          <span className="mt-1 block">
                            <Badge tone="warning">{text.refundRequested}</Badge>
                          </span>
                        )}
                      </Td>
                      <Td>
                        <div className="flex flex-wrap items-center gap-2">
                          {row.invoice_url && (
                            <a
                              href={row.invoice_url}
                              target="_blank"
                              rel="noreferrer"
                              className={INLINE_LINK_CLASSES}
                            >
                              {text.invoice}
                            </a>
                          )}
                          {refundableUsd(row) > 0 &&
                            row.status !== "failed" &&
                            !row.refund_requested_at && (
                              <Button
                                size="sm"
                                onClick={() => {
                                  setAmount("");
                                  setRefunding(row);
                                }}
                              >
                                {text.refund}
                              </Button>
                            )}
                        </div>
                      </Td>
                    </Tr>
                  ))}
                </tbody>
              </Table>
              <Pager
                offset={data.offset}
                limit={data.limit}
                total={data.total}
                shown={data.transactions.length}
                isLoading={transactions.isFetching}
                onChange={(next) => go({ offset: next })}
              />
            </Card>
          )
        }
      </QueryBody>
      <ConfirmDialog
        isOpen={refunding !== null}
        title={text.refundTitle}
        confirmLabel={text.refund}
        isConfirming={refund.isPending}
        onCancel={() => setRefunding(null)}
        onConfirm={() => {
          if (!refunding) return;
          refund.mutate(
            { id: refunding.id, amountUsd: amount.trim() === "" ? null : amount.trim() },
            {
              onSuccess: () => {
                setRefunding(null);
                showToast({ tone: "success", message: text.refundDone, duration: 4000 });
              },
              onError: () => setRefunding(null),
            },
          );
        }}
      >
        {refunding && (
          <div className="flex flex-col gap-3">
            <p>{text.refundBody(formatUsd(refundableUsd(refunding)))}</p>
            <Field label={text.refundAmount}>
              {(props) => (
                <input
                  {...props}
                  type="number"
                  min="0.01"
                  step="0.01"
                  max={refundableUsd(refunding)}
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                  className={INPUT_CLASSES}
                />
              )}
            </Field>
          </div>
        )}
      </ConfirmDialog>
    </>
  );
}
