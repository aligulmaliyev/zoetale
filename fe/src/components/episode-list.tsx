"use client";

import Link from "next/link";
import { useState } from "react";

import { BulkDeleteDialog, DeletionResultAlert } from "@/components/deletion-dialogs";
import { MediaFrame } from "@/components/media-frame";
import { CardCheckbox, SelectionBar } from "@/components/selection-bar";
import { SetupChecklist, isSetupComplete, setupSteps } from "@/components/setup-checklist";
import { StageBadge } from "@/components/stage-badge";
import { StageLoadError } from "@/components/stage-layout";
import { StageTrack } from "@/components/stage-track";
import { FOCUS_RING, buttonClasses } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Card } from "@/components/ui/card";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useEpisodes, useSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { DeletionResult } from "@/lib/api-client";
import { toggled, toggledAll } from "@/lib/deletion";
import { routes } from "@/lib/routes";

/** The episodes of a series as cards; they can be selected and deleted together. */
export function EpisodeList({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const series = useSeries(seriesId);
  const episodes = useEpisodes(seriesId);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [isBulkOpen, setIsBulkOpen] = useState(false);
  const [bulkResult, setBulkResult] = useState<DeletionResult | null>(null);

  if (series.isPending || episodes.isPending) {
    return (
      <div aria-hidden="true" className="flex flex-col gap-4">
        <Card className="h-28 animate-pulse" />
        <Card className="h-20 animate-pulse" />
      </div>
    );
  }
  if (series.error || episodes.error) {
    return (
      <StageLoadError
        error={series.error ?? episodes.error}
        onRetry={() => {
          void series.refetch();
          void episodes.refetch();
        }}
      />
    );
  }

  const steps = setupSteps(series.data, episodes.data.length, messages);
  const chosen = episodes.data.filter((episode) => selected.has(episode.id));

  return (
    <div className="flex flex-col gap-6">
      {!isSetupComplete(steps) && <SetupChecklist seriesId={seriesId} steps={steps} />}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <h2 className="font-display text-xl font-semibold tracking-tight">
          {messages.episodes.title}
        </h2>
        <Link
          href={routes.series(seriesId).newEpisode}
          className={`${buttonClasses("primary")} self-start`}
        >
          <Icon name="plus" />
          {messages.episodes.newEpisode}
        </Link>
      </div>

      {bulkResult && (
        <DeletionResultAlert result={bulkResult} onDismiss={() => setBulkResult(null)} />
      )}
      {episodes.data.length > 0 && (
        <SelectionBar
          selectedCount={chosen.length}
          totalCount={episodes.data.length}
          onToggleAll={() =>
            setSelected(
              toggledAll(
                selected,
                episodes.data.map((episode) => episode.id),
              ),
            )
          }
          onClear={() => setSelected(new Set())}
          onDelete={() => setIsBulkOpen(true)}
        />
      )}
      {episodes.data.length === 0 ? (
        <EmptyState hasZoe body={messages.episodes.empty} />
      ) : (
        <ol className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {episodes.data.map((episode, index) => {
            const isCompleted = episode.stage === "completed";
            return (
              <li key={episode.id}>
                <Card className="group relative flex h-full flex-col overflow-hidden transition-[border-color,box-shadow] duration-200 focus-within:border-border-strong hover:border-border-strong hover:shadow-mid motion-reduce:transition-none">
                  <MediaFrame className="flex aspect-video items-center justify-center border-b border-border">
                    {episode.thumbnail_url ? (
                      <MediaImage
                        fileUrl={episode.thumbnail_url}
                        alt=""
                        sizes="(min-width: 1280px) 400px, (min-width: 640px) 50vw, 100vw"
                        className="size-full object-cover"
                      />
                    ) : (
                      <Icon name="film" className="size-8 text-media-foreground/40" />
                    )}
                    <CardCheckbox
                      label={messages.deletion.select(episode.title)}
                      isChecked={selected.has(episode.id)}
                      onToggle={() => setSelected(toggled(selected, episode.id))}
                    />
                    <span className="timecode absolute bottom-2.5 left-3 rounded-[4px] bg-media/75 px-2 py-0.5 text-[0.6875rem] text-media-foreground/85">
                      {messages.episodes.sceneCount(episode.scene_count)}
                    </span>
                    {episode.review_count > 0 && (
                      <span className="absolute top-2.5 right-3 inline-flex items-center gap-2 rounded-pill bg-accent px-2 py-0.5 text-[0.6875rem] font-semibold text-accent-contrast-foreground">
                        <span aria-hidden="true" className="size-1.5 rounded-pill bg-current" />
                        {messages.projectList.reviewCount(episode.review_count)}
                      </span>
                    )}
                  </MediaFrame>
                  <div className="flex flex-1 flex-col gap-3 p-4">
                    <StageTrack stage={episode.stage} />
                    <div className="flex items-start gap-3">
                      <span className="timecode mt-0.5 text-xs text-muted">
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <h3 className="min-w-0 flex-1 leading-snug font-semibold break-words">
                        <Link
                          href={
                            isCompleted
                              ? routes.project(episode.id).render
                              : routes.project(episode.id).root
                          }
                          className={`rounded-control after:absolute after:inset-0 after:rounded-card ${FOCUS_RING}`}
                        >
                          {episode.title}
                        </Link>
                      </h3>
                      <StageBadge stage={episode.stage} />
                    </div>
                    <p className="line-clamp-2 text-sm text-muted-strong">{episode.topic}</p>
                  </div>
                </Card>
              </li>
            );
          })}
        </ol>
      )}
      <BulkDeleteDialog
        isOpen={isBulkOpen}
        items={chosen.map((episode) => ({ type: "project", id: episode.id, name: episode.title }))}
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
