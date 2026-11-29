"use client";

import Link from "next/link";
import { useSelectedLayoutSegment } from "next/navigation";
import type { ReactNode } from "react";

import { BackLink } from "@/components/back-link";
import { languageName } from "@/components/series-list";
import { GenerationActivity } from "@/components/generation-activity";
import { SpendingSummary } from "@/components/spending-summary";
import { StageLoadError } from "@/components/stage-layout";
import { WORKSPACE_MEDIA_QUERY } from "@/components/stage-workspace";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useSeriesSpending } from "@/hooks/use-animation";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useSeries, useSeriesJobPolling } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import { routes } from "@/lib/routes";

export const SERIES_TABS = [
  "episodes",
  "characters",
  "locations",
  "music",
  "export",
  "settings",
] as const;
export type SeriesTab = (typeof SERIES_TABS)[number];

const TAB_ICONS: Record<SeriesTab, IconName> = {
  episodes: "film",
  characters: "users",
  locations: "pin",
  music: "music",
  export: "share",
  settings: "sliders",
};

/** A show's workspace: its title and standards, one row of sections, then the section. */
export function SeriesShell({ seriesId, children }: { seriesId: string; children: ReactNode }) {
  const messages = useMessages();
  const { data: series, error, refetch } = useSeries(seriesId);
  const spending = useSeriesSpending(seriesId);
  const segment = useSelectedLayoutSegment();
  const activeTab = SERIES_TABS.find((tab) => tab === segment) ?? null;
  const { activeJobs } = useSeriesJobPolling(seriesId);
  // The Characters tab is a full-height frame on wide screens (list, studio, inspector).
  const isFramed = useMediaQuery(WORKSPACE_MEDIA_QUERY) && activeTab === "characters";

  if (isFramed) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <header className="sticky top-10 z-10 flex h-10 shrink-0 items-center gap-2 border-b border-divider bg-panel px-3">
          <Link
            href={routes.allSeries}
            className={`flex h-control shrink-0 items-center gap-1 rounded-control px-2 text-xs text-muted hover:text-foreground ${FOCUS_RING}`}
          >
            <Icon name="chevronLeft" className="size-3.5 shrink-0" />
            {messages.series.allSeries}
          </Link>
          <span aria-hidden="true" className="h-4 w-px shrink-0 bg-divider" />
          <h1 className="max-w-64 min-w-0 truncate text-sm font-semibold">{series?.title}</h1>
          <nav aria-label={messages.series.tabsLabel} className="min-w-0 overflow-x-auto">
            <ul className="flex gap-0.5">
              {SERIES_TABS.map((tab) => {
                const isActive = tab === activeTab;
                return (
                  <li key={tab} className="shrink-0">
                    <Link
                      href={routes.series(seriesId).tab(tab)}
                      aria-current={isActive ? "page" : undefined}
                      className={`flex h-control items-center gap-2 rounded-control px-2 text-xs font-medium whitespace-nowrap ${FOCUS_RING} ${
                        isActive
                          ? "bg-surface-pressed text-foreground"
                          : "text-muted hover:text-foreground"
                      }`}
                    >
                      <Icon name={TAB_ICONS[tab]} className="size-3.5" />
                      {messages.series.tabs[tab]}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          <div className="ml-auto hidden shrink-0 text-xs xl:block [&_p]:text-xs">
            <SpendingSummary spending={spending.data} />
          </div>
        </header>
        <main id="main" tabIndex={-1} className="flex min-h-0 flex-1 flex-col focus:outline-none">
          {error ? (
            <div className="p-4">
              <SeriesLoadError error={error} onRetry={() => void refetch()} />
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8 lg:px-10">
      <header className="flex flex-col gap-5">
        <BackLink href={routes.allSeries} label={messages.series.allSeries} />
        {series ? (
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div className="flex min-w-0 flex-col gap-2">
              <h1 className="min-w-0 font-display text-2xl leading-tight font-semibold tracking-tight break-words sm:text-3xl">
                {series.title}
              </h1>
              <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
                <span className="inline-flex items-center gap-2">
                  <Icon name="globe" className="size-3.5" />
                  {messages.series.languageAndRatio(
                    languageName(series.language, messages),
                    series.aspect_ratio,
                  )}
                </span>
                <span className="inline-flex items-center gap-2">
                  <Icon name="users" className="size-3.5" />
                  {messages.seriesList.characterCount(series.characters.length)}
                </span>
              </p>
            </div>
            <SpendingSummary spending={spending.data} />
          </div>
        ) : (
          !error && <div className="h-9 w-72 animate-pulse rounded-control bg-surface-subtle" />
        )}
        {!error && (
          <nav
            aria-label={messages.series.tabsLabel}
            className="overflow-x-auto border-b border-border"
          >
            <ul className="flex gap-1">
              {SERIES_TABS.map((tab) => {
                const isActive = tab === activeTab;
                return (
                  <li key={tab} className="shrink-0">
                    <Link
                      href={routes.series(seriesId).tab(tab)}
                      aria-current={isActive ? "page" : undefined}
                      className={`relative flex min-h-11 items-center gap-2 rounded-t-control px-3 text-sm font-medium whitespace-nowrap ${FOCUS_RING} ${
                        isActive
                          ? "text-foreground"
                          : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
                      }`}
                    >
                      <Icon name={TAB_ICONS[tab]} className="size-4" />
                      {messages.series.tabs[tab]}
                      {isActive && (
                        <span
                          aria-hidden="true"
                          className="absolute inset-x-2 -bottom-px h-0.5 rounded-pill bg-foreground"
                        />
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
        )}
      </header>
      {series && <GenerationActivity jobs={activeJobs} />}
      <main id="main" tabIndex={-1} className="flex flex-col focus:outline-none">
        {error ? <SeriesLoadError error={error} onRetry={() => void refetch()} /> : children}
      </main>
    </div>
  );
}

/** M41: a deleted (or never existing) one gets the not-found card, a failure its own state. */
function SeriesLoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return <StageLoadError error={error} onRetry={onRetry} />;
}
