"use client";

import { CreditsOf } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { CostChart } from "@/components/cost-chart";
import { Loading } from "@/components/loading";
import { PageHeader, Section } from "@/components/page-header";
import { Pager } from "@/components/pager";
import { UserFilter } from "@/components/user-filter";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { Table, TableHead, Td, Th, Tr } from "@/components/ui/table";
import { useCosts, useVideoCosts } from "@/hooks/use-admin";
import { formatDateTime, formatDuration } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import { getApiBaseUrl } from "@/lib/api-client";
import {
  COST_KINDS,
  COST_PROVIDERS,
  costFilterQuery,
  costFiltersFrom,
  costsCsvUrl,
  EMPTY_COST_FILTERS,
  type CostFilters,
} from "@/lib/costs";
import { formatUsd } from "@/lib/money";

const LINK_CLASSES =
  "rounded-control text-primary underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

function providerName(provider: string, messages: Messages): string {
  return provider in messages.providers
    ? messages.providers[provider as keyof Messages["providers"]]
    : provider;
}

/** A ledger row's billed units as "key value" pairs ("characters 812 · seconds 6"). */
function unitsText(units: Record<string, unknown>): string {
  return Object.entries(units)
    .filter(([, value]) => value !== null && typeof value !== "object")
    .map(([key, value]) => `${key} ${String(value)}`)
    .join(" · ");
}

function Filters({
  filters,
  onChange,
}: {
  filters: CostFilters;
  onChange: (next: CostFilters) => void;
}) {
  const messages = useMessages();
  const text = messages.costs;
  const hasFilters = costFilterQuery(filters) !== "";
  return (
    <Section
      id="cost-filters"
      title={text.filtersTitle}
      actions={
        <Button
          size="sm"
          variant="ghost"
          disabled={!hasFilters}
          onClick={() => onChange(EMPTY_COST_FILTERS)}
        >
          {text.reset}
        </Button>
      }
    >
      <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <Field label={text.provider}>
          {(props) => (
            <select
              {...props}
              value={filters.provider}
              onChange={(event) => onChange({ ...filters, provider: event.target.value })}
              className={INPUT_CLASSES}
            >
              <option value="">{text.allProviders}</option>
              {COST_PROVIDERS.map((provider) => (
                <option key={provider} value={provider}>
                  {messages.providers[provider]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={text.kind}>
          {(props) => (
            <select
              {...props}
              value={filters.kind}
              onChange={(event) =>
                onChange({
                  ...filters,
                  kind: COST_KINDS.find((kind) => kind === event.target.value) ?? "",
                })
              }
              className={INPUT_CLASSES}
            >
              <option value="">{text.allKinds}</option>
              {COST_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {messages.costKinds[kind]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <UserFilter
          label={text.user}
          placeholder={text.userPlaceholder}
          onlyLabel={messages.jobs.onlyUser}
          clearLabel={messages.jobs.clearUser}
          userId={filters.userId}
          onChange={(userId) => onChange({ ...filters, userId })}
        />
        <Field label={text.from}>
          {(props) => (
            <input
              {...props}
              type="date"
              value={filters.dateFrom}
              max={filters.dateTo || undefined}
              onChange={(event) => onChange({ ...filters, dateFrom: event.target.value })}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field label={text.to}>
          {(props) => (
            <input
              {...props}
              type="date"
              value={filters.dateTo}
              min={filters.dateFrom || undefined}
              onChange={(event) => onChange({ ...filters, dateTo: event.target.value })}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      </div>
    </Section>
  );
}

function PerVideo({ filterQuery }: { filterQuery: string }) {
  const messages = useMessages();
  const text = messages.costs;
  const videos = useVideoCosts(filterQuery);
  return (
    <Section id="per-video" title={text.perVideoTitle}>
      <p className="px-4 pt-3 text-sm text-muted-strong">{text.perVideoIntro}</p>
      {videos.error && (
        <div className="p-4">
          <div className="rounded-card border border-border bg-panel px-4 py-2">
            <ErrorState
              variant="section"
              error={videos.error}
              onRetry={() => void videos.refetch()}
              isRetrying={videos.isFetching}
            />
          </div>
        </div>
      )}
      {!videos.data ? (
        !videos.error && <Loading />
      ) : videos.data.videos.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted">{text.emptyVideos}</p>
      ) : (
        <Table label={text.perVideoTitle} minWidth="min-w-[60rem]" isFixed>
          <TableHead>
            <Th>{text.project}</Th>
            <Th className="w-36">{text.owner}</Th>
            <Th className="w-24">{text.format}</Th>
            <Th className="w-32">{text.stage}</Th>
            <Th className="w-20 text-right">{text.scenes}</Th>
            <Th className="w-20 text-right">{text.length}</Th>
            <Th className="w-48">{text.byKind}</Th>
            <Th className="w-28 text-right">{text.cost}</Th>
          </TableHead>
          <tbody>
            {videos.data.videos.map((video) => (
              <Tr key={video.project_id}>
                <Td>
                  <Link
                    href={`/projects/${video.project_id}`}
                    title={video.title}
                    className={`block truncate ${LINK_CLASSES}`}
                  >
                    {video.title}
                  </Link>
                </Td>
                <Td className="truncate text-muted-strong" title={video.owner_email ?? undefined}>
                  {video.owner_email ?? "—"}
                </Td>
                <Td className="truncate">{messages.formats[video.format]}</Td>
                <Td>
                  <Badge tone={video.stage === "completed" ? "success" : "neutral"}>
                    {messages.stages[video.stage]}
                  </Badge>
                </Td>
                <Td className="timecode text-right">{video.scene_count}</Td>
                <Td className="timecode text-right">
                  {video.render_duration_ms === null
                    ? "—"
                    : formatDuration(video.render_duration_ms)}
                </Td>
                <Td className="text-xs break-words text-muted-strong">
                  {video.by_kind
                    .map((line) => `${messages.costKinds[line.kind]} ${formatUsd(line.cost_usd)}`)
                    .join(" · ")}
                </Td>
                <Td className="timecode text-right font-semibold whitespace-nowrap">
                  {formatUsd(video.cost_usd)} <CreditsOf usd={video.cost_usd} />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

export function CostsPage() {
  const messages = useMessages();
  const text = messages.costs;
  const { locale } = useLocale();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const filters = costFiltersFrom(params);
  const filterQuery = costFilterQuery(filters);
  const offset = Math.max(0, Number(params.get("offset")) || 0);
  const costs = useCosts(filterQuery, offset);

  function go(nextFilters: CostFilters, nextOffset = 0) {
    const query = costFilterQuery(nextFilters);
    const page = nextOffset > 0 ? `${query === "" ? "?" : "&"}offset=${nextOffset}` : "";
    router.replace(`${pathname}${query}${page}`);
  }

  return (
    <>
      <PageHeader
        title={text.title}
        intro={text.intro}
        actions={
          <a
            href={costsCsvUrl(getApiBaseUrl(), filters)}
            download
            className={buttonClasses("secondary", "md")}
          >
            <Icon name="download" className="size-4" />
            {text.csv}
          </a>
        }
      />
      <Filters filters={filters} onChange={(next) => go(next)} />
      {costs.error && (
        <div className="rounded-card border border-border bg-panel px-4 py-2">
          <ErrorState
            variant="section"
            error={costs.error}
            onRetry={() => void costs.refetch()}
            isRetrying={costs.isFetching}
          />
        </div>
      )}

      <Section
        id="daily"
        title={text.chartTitle}
        actions={
          costs.data && (
            <span className="flex items-baseline gap-2">
              <span className="text-xs text-muted">{text.total}</span>
              <span className="timecode text-base font-semibold">
                {formatUsd(costs.data.total_usd)} <CreditsOf usd={costs.data.total_usd} />
              </span>
            </span>
          )
        }
      >
        {!costs.data ? !costs.error && <Loading /> : <CostChart daily={costs.data.daily} />}
      </Section>

      <Section
        id="ledger"
        title={text.ledgerTitle}
        actions={
          costs.data && (
            <span className="text-xs text-muted">
              {text.rows}: <span className="timecode">{costs.data.total}</span>
            </span>
          )
        }
      >
        {!costs.data ? (
          !costs.error && <Loading />
        ) : costs.data.rows.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">{text.empty}</p>
        ) : (
          <div aria-busy={costs.isFetching || undefined}>
            <Table label={text.ledgerTitle} minWidth="min-w-[60rem]" isFixed>
              <TableHead>
                <Th className="w-28">{text.time}</Th>
                <Th className="w-36">{text.owner}</Th>
                <Th>{text.project}</Th>
                <Th className="w-28">{text.kind}</Th>
                <Th className="w-26">{text.provider}</Th>
                <Th className="w-28">{text.model}</Th>
                <Th className="w-32">{text.units}</Th>
                <Th className="w-28 text-right">{text.cost}</Th>
              </TableHead>
              <tbody>
                {costs.data.rows.map((row) => (
                  <Tr key={row.id}>
                    <Td className="text-xs text-muted-strong">
                      {formatDateTime(row.created_at, locale)}
                    </Td>
                    <Td>
                      <button
                        type="button"
                        title={row.owner_email ?? row.owner_id}
                        onClick={() => go({ ...filters, userId: row.owner_id })}
                        className={`block max-w-full truncate text-left ${LINK_CLASSES}`}
                      >
                        {row.owner_email ?? row.owner_id}
                      </button>
                    </Td>
                    <Td>
                      {row.project_id ? (
                        <Link
                          href={`/projects/${row.project_id}`}
                          title={row.project_title ?? row.project_id}
                          className={`block truncate ${LINK_CLASSES}`}
                        >
                          {row.project_title ?? row.project_id}
                        </Link>
                      ) : (
                        <span className="text-faint">—</span>
                      )}
                    </Td>
                    <Td className="truncate" title={messages.costKinds[row.kind]}>
                      {messages.costKinds[row.kind]}
                    </Td>
                    <Td className="truncate" title={providerName(row.provider, messages)}>
                      {providerName(row.provider, messages)}
                    </Td>
                    <Td className="timecode truncate text-xs text-muted-strong" title={row.model}>
                      {row.model}
                    </Td>
                    <Td
                      className="timecode truncate text-xs text-muted-strong"
                      title={unitsText(row.units)}
                    >
                      {unitsText(row.units)}
                    </Td>
                    {/* The column that matters most: right-aligned, never truncated. */}
                    <Td className="timecode text-right whitespace-nowrap">
                      {row.cost_usd === null ? (
                        <span className="whitespace-normal text-accent">{text.unknownPrice}</span>
                      ) : (
                        <>
                          {formatUsd(row.cost_usd)} <CreditsOf usd={row.cost_usd} />
                        </>
                      )}
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
            <Pager
              offset={costs.data.offset}
              limit={costs.data.limit}
              total={costs.data.total}
              shown={costs.data.rows.length}
              isLoading={costs.isFetching}
              onChange={(next) => go(filters, next)}
            />
          </div>
        )}
      </Section>

      <PerVideo filterQuery={filterQuery} />
    </>
  );
}
