"use client";

import Link from "next/link";

import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useSeriesList } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import { routes } from "@/lib/routes";

/** Locations and music belong to a series: this lists the series, each opening that tab. */
export function SeriesTabIndex({
  tab,
  emptyText,
}: {
  tab: "locations" | "music";
  emptyText: string;
}) {
  const messages = useMessages();
  const openLabel = tab === "music" ? messages.musicIndex.open : messages.locationsIndex.open;
  const series = useSeriesList();
  if (series.isPending) {
    return <div aria-hidden="true" className="h-32 animate-pulse rounded-card bg-surface-subtle" />;
  }
  if (!series.data || series.data.length === 0) {
    return <p className="text-sm text-muted">{emptyText}</p>;
  }
  return (
    <ul className="flex flex-col divide-y divide-divider overflow-hidden rounded-card border border-border bg-surface">
      {series.data.map((item) => (
        <li key={item.id}>
          <Link
            href={routes.series(item.id).tab(tab)}
            aria-label={openLabel(item.title)}
            className={`flex h-row items-center gap-3 px-3 text-sm hover:bg-surface-subtle ${FOCUS_RING}`}
          >
            <Icon name="layers" className="size-4 text-muted" />
            <span className="min-w-0 flex-1 truncate font-medium">{item.title}</span>
            <span className="timecode text-xs text-faint">{item.language}</span>
            <Icon name="chevronRight" className="size-4 text-muted" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
