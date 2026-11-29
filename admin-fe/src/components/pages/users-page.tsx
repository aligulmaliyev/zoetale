"use client";

import { CreditsOf } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Loading } from "@/components/loading";
import { PageHeader } from "@/components/page-header";
import { Pager } from "@/components/pager";
import { RoleBadge, UserStatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useUsers } from "@/hooks/use-admin";
import { formatDate, formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { csvUrl } from "@/lib/admin-ops";
import { queryString } from "@/lib/api-client";
import { formatUsd } from "@/lib/money";
import { formatBytes } from "@/lib/storage";

const SEARCH_DELAY_MS = 300;

/** M43: the users list's filters, kept in the page address (the API's parameter names). */
export const USER_FILTER_KEYS = [
  "plan",
  "status",
  "tag",
  "credits_below",
  "spent_over_usd",
  "signed_up_from",
  "signed_up_to",
] as const;
type UserFilterKey = (typeof USER_FILTER_KEYS)[number];
const USER_STATUSES = ["active", "disabled", "deleting"] as const;

export function userFiltersFrom(params: URLSearchParams): Record<string, string> {
  const filters: Record<string, string> = {};
  for (const key of USER_FILTER_KEYS) {
    const value = params.get(key)?.trim();
    if (value) filters[key] = value;
  }
  return filters;
}

function UserFilters({
  filters,
  onChange,
}: {
  filters: Record<string, string>;
  onChange: (key: UserFilterKey, value: string) => void;
}) {
  const messages = useMessages();
  const text = messages.ops.usersFilter;
  const input = (key: UserFilterKey, label: string, type: string) => (
    <input
      key={key}
      type={type}
      aria-label={label}
      placeholder={type === "date" ? undefined : label}
      title={label}
      defaultValue={filters[key] ?? ""}
      onBlur={(event) => onChange(key, event.target.value.trim())}
      onKeyDown={(event) => {
        if (event.key === "Enter") onChange(key, event.currentTarget.value.trim());
      }}
      className={INPUT_CLASSES}
    />
  );
  return (
    <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-7">
      {input("plan", text.plan, "text")}
      <select
        aria-label={text.status}
        value={filters.status ?? ""}
        onChange={(event) => onChange("status", event.target.value)}
        className={INPUT_CLASSES}
      >
        <option value="">{messages.ops.anyStatus}</option>
        {USER_STATUSES.map((status) => (
          <option key={status} value={status}>
            {messages.userStatuses[status]}
          </option>
        ))}
      </select>
      {input("tag", text.tag, "text")}
      {input("credits_below", text.creditsBelow, "number")}
      {input("spent_over_usd", text.spentOver, "number")}
      {input("signed_up_from", text.signedUpFrom, "date")}
      {input("signed_up_to", text.signedUpTo, "date")}
    </div>
  );
}

export function UsersPage() {
  const messages = useMessages();
  const text = messages.users;
  const { locale } = useLocale();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const query = params.get("q") ?? "";
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const filters = userFiltersFrom(params);
  const [draft, setDraft] = useState(query);
  const users = useUsers(query, offset, filters);
  const hasFilters = Object.keys(filters).length > 0;

  // The search follows typing after a short pause; it starts again at the first page.
  useEffect(() => {
    if (draft.trim() === query) return;
    const timer = window.setTimeout(() => {
      router.replace(`${pathname}${queryString({ ...userFiltersFrom(params), q: draft.trim() })}`);
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [draft, query, pathname, router, params]);

  function setFilter(key: UserFilterKey, value: string) {
    if ((filters[key] ?? "") === value) return;
    router.replace(`${pathname}${queryString({ ...filters, [key]: value, q: query })}`);
  }

  return (
    <>
      <PageHeader
        title={text.title}
        intro={text.intro}
        actions={
          <a
            href={csvUrl("/admin/users.csv", { ...filters, q: query })}
            className={buttonClasses("secondary", "sm")}
          >
            {messages.ops.csv}
          </a>
        }
      />
      <div className="relative max-w-md">
        <Icon
          name="search"
          className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted"
        />
        <input
          type="search"
          value={draft}
          aria-label={text.search}
          placeholder={text.searchPlaceholder}
          onChange={(event) => setDraft(event.target.value)}
          className={`${INPUT_CLASSES} pl-9`}
        />
      </div>
      <UserFilters key={JSON.stringify(filters)} filters={filters} onChange={setFilter} />
      {hasFilters && (
        <div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => router.replace(`${pathname}${queryString({ q: query })}`)}
          >
            {messages.ops.clearFilters}
          </Button>
        </div>
      )}
      {users.error && (
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={users.error}
            onRetry={() => void users.refetch()}
            isRetrying={users.isFetching}
          />
        </div>
      )}
      {!users.data ? (
        !users.error && <Loading />
      ) : users.data.users.length === 0 ? (
        <EmptyState body={query === "" && !hasFilters ? text.empty : text.noMatches} />
      ) : (
        <Card aria-busy={users.isFetching || undefined}>
          <Table label={text.title} minWidth="min-w-[80rem]">
            <TableHead>
              <Th>{text.email}</Th>
              <Th>{text.role}</Th>
              <Th>{text.status}</Th>
              <Th>{messages.ops.usersFilter.plan_column}</Th>
              <Th className="text-right">{messages.ops.usersFilter.credits_column}</Th>
              <Th>{text.created}</Th>
              <Th>{text.lastSignIn}</Th>
              <Th>{text.geminiKey}</Th>
              <Th className="text-right">{text.spendMonth}</Th>
              <Th className="text-right">{text.spendTotal}</Th>
              <Th className="text-right">{text.projects}</Th>
              <Th className="text-right">{text.series}</Th>
              <Th className="text-right">{text.activeJobs}</Th>
              <Th className="text-right">{text.storage}</Th>
            </TableHead>
            <tbody>
              {users.data.users.map((user) => (
                <Tr key={user.id}>
                  <Td className="max-w-72">
                    <Link
                      href={`/users/${user.id}`}
                      className="block truncate font-medium text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                    >
                      {user.email ?? text.noEmail}
                    </Link>
                    {user.display_name && (
                      <span className="block truncate text-xs text-muted">{user.display_name}</span>
                    )}
                  </Td>
                  <Td>
                    <RoleBadge role={user.role} />
                  </Td>
                  <Td>
                    <UserStatusBadge status={user.status} />
                  </Td>
                  <Td>
                    <span className="timecode">{user.plan_code}</span>
                    {(user.tags ?? []).length > 0 && (
                      <span className="mt-1 flex flex-wrap gap-1">
                        {(user.tags ?? []).map((tag) => (
                          <Badge key={tag} tone="neutral">
                            {tag}
                          </Badge>
                        ))}
                      </span>
                    )}
                  </Td>
                  <Td className="timecode text-right">{user.credits}</Td>
                  <Td className="whitespace-nowrap text-muted-strong">
                    {formatDate(user.created_at, locale)}
                  </Td>
                  <Td className="whitespace-nowrap text-muted-strong">
                    {user.last_login_at
                      ? formatDateTime(user.last_login_at, locale)
                      : messages.common.never}
                  </Td>
                  <Td>{user.has_api_key ? messages.common.yes : messages.common.no}</Td>
                  <Td className="timecode text-right">
                    {formatUsd(user.spend_month_usd)} <CreditsOf usd={user.spend_month_usd} />
                  </Td>
                  <Td className="timecode text-right">
                    {formatUsd(user.spend_total_usd)} <CreditsOf usd={user.spend_total_usd} />
                  </Td>
                  <Td className="timecode text-right">{user.project_count}</Td>
                  <Td className="timecode text-right">{user.series_count}</Td>
                  <Td className="timecode text-right">{user.active_jobs}</Td>
                  <Td className="timecode text-right whitespace-nowrap">
                    {formatBytes(user.storage_used_bytes)}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
          <Pager
            offset={users.data.offset}
            limit={users.data.limit}
            total={users.data.total}
            shown={users.data.users.length}
            isLoading={users.isFetching}
            onChange={(next) =>
              router.replace(
                `${pathname}${queryString({ ...filters, q: query, offset: next || null })}`,
              )
            }
          />
        </Card>
      )}
    </>
  );
}
