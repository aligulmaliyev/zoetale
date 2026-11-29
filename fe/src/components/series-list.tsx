"use client";

import Link from "next/link";
import { useState } from "react";

import { BulkDeleteDialog, DeletionResultAlert } from "@/components/deletion-dialogs";
import { MediaFrame } from "@/components/media-frame";
import { CardCheckbox, SelectionBar } from "@/components/selection-bar";
import { ErrorAlert } from "@/components/ui/alert";
import { EmptyState } from "@/components/ui/empty-state";
import { Button, FOCUS_RING, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useSeriesList } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { DeletionResult, SeriesSummary } from "@/lib/api-client";
import { toggled, toggledAll } from "@/lib/deletion";
import { routes } from "@/lib/routes";

/** Series as cards that show their cast; `limit` shows only the most recent. The full list
 * (no `limit`) can select series and delete them together. */
export function SeriesList({ limit }: { limit?: number }) {
  const messages = useMessages();
  const { data: series, isPending, error, refetch } = useSeriesList();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [isBulkOpen, setIsBulkOpen] = useState(false);
  const [bulkResult, setBulkResult] = useState<DeletionResult | null>(null);
  const canSelect = limit === undefined;

  if (isPending) {
    return (
      <div aria-hidden="true" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        <Card className="h-60 animate-pulse" />
        <Card className="h-60 animate-pulse" />
      </div>
    );
  }
  if (error) {
    return (
      <div className="flex flex-col items-start gap-3">
        <ErrorAlert error={error} />
        <Button onClick={() => void refetch()}>{messages.common.retry}</Button>
      </div>
    );
  }
  const resultAlert = bulkResult && (
    <DeletionResultAlert result={bulkResult} onDismiss={() => setBulkResult(null)} />
  );
  if (series.length === 0) {
    return (
      <div className="flex flex-col gap-4">
        {resultAlert}
        <EmptyState
          hasZoe
          title={messages.seriesList.emptyTitle}
          body={messages.seriesList.emptyBody}
          action={
            <Link href={routes.newSeries} className={buttonClasses("secondary")}>
              <Icon name="plus" />
              {messages.home.newSeries}
            </Link>
          }
        />
      </div>
    );
  }

  const shown = limit === undefined ? series : series.slice(0, limit);
  const chosen = series.filter((item) => selected.has(item.id));
  return (
    <div className="flex flex-col gap-4">
      {resultAlert}
      {canSelect && (
        <SelectionBar
          selectedCount={chosen.length}
          totalCount={series.length}
          onToggleAll={() =>
            setSelected(
              toggledAll(
                selected,
                series.map((item) => item.id),
              ),
            )
          }
          onClear={() => setSelected(new Set())}
          onDelete={() => setIsBulkOpen(true)}
        />
      )}
      <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((item) => (
          <li key={item.id}>
            <SeriesCard
              series={item}
              selection={
                canSelect
                  ? {
                      isChecked: selected.has(item.id),
                      onToggle: () => setSelected(toggled(selected, item.id)),
                    }
                  : null
              }
            />
          </li>
        ))}
      </ul>
      <BulkDeleteDialog
        isOpen={isBulkOpen}
        items={chosen.map((item) => ({ type: "series", id: item.id, name: item.title }))}
        onCancel={() => setIsBulkOpen(false)}
        onDeleted={(result) => {
          setIsBulkOpen(false);
          setSelected(new Set());
          setBulkResult(result);
        }}
      />
    </div>
  );
}

function SeriesCard({
  series,
  selection,
}: {
  series: SeriesSummary;
  selection: { isChecked: boolean; onToggle: () => void } | null;
}) {
  const messages = useMessages();
  const faces = series.cast_preview_urls;
  return (
    <Card className="group relative flex h-full flex-col overflow-hidden transition-[border-color,box-shadow] duration-200 focus-within:border-border-strong hover:border-border-strong hover:shadow-mid motion-reduce:transition-none">
      <MediaFrame className="flex aspect-[16/7] items-end justify-center border-b border-border px-6">
        {selection && (
          <CardCheckbox
            label={messages.deletion.select(series.title)}
            isChecked={selection.isChecked}
            onToggle={selection.onToggle}
          />
        )}
        {faces.length > 0 ? (
          <div className="flex h-[88%] items-end justify-center -space-x-4">
            {faces.map((url, index) => (
              <MediaImage
                key={url}
                fileUrl={url}
                alt=""
                sizes="120px"
                className={`h-full w-auto max-w-[30%] object-contain object-bottom drop-shadow-[0_8px_16px_rgb(0_0_0/0.5)] transition-transform duration-300 group-hover:-translate-y-1 motion-reduce:transition-none ${
                  index % 2 === 1 ? "scale-95" : ""
                }`}
              />
            ))}
          </div>
        ) : (
          <span className="mb-[12%] flex flex-col items-center gap-2 text-media-foreground/45">
            <Icon name="users" className="size-8" />
          </span>
        )}
      </MediaFrame>
      <div className="flex flex-1 flex-col gap-2 p-4">
        <h3 className="font-semibold leading-snug break-words">
          <Link
            href={routes.series(series.id).episodes}
            className={`rounded-control after:absolute after:inset-0 after:rounded-card ${FOCUS_RING}`}
          >
            {series.title}
          </Link>
        </h3>
        <p className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
          <span className="inline-flex items-center gap-2">
            <Icon name="users" className="size-3.5" />
            {messages.seriesList.characterCount(series.character_count)}
          </span>
          <span className="inline-flex items-center gap-2">
            <Icon name="globe" className="size-3.5" />
            {messages.series.languageAndRatio(
              languageName(series.language, messages),
              series.aspect_ratio,
            )}
          </span>
        </p>
      </div>
    </Card>
  );
}

export function languageName(code: string, messages: Messages): string {
  return (messages.languages as Record<string, string>)[code] ?? code;
}
