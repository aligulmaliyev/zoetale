"use client";

import { useEffect, useState } from "react";

import { EmptyState } from "@/components/ui/empty-state";
import { CompilationCard } from "@/components/compilation-card";
import { CompilationEditor } from "@/components/compilation-editor";
import type { AspectRatio } from "@/components/scene-image-card";
import { StageLoadError } from "@/components/stage-layout";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ZipExportCard } from "@/components/zip-export-card";
import { useCompilations, useCreateCompilation, useSeriesJobs } from "@/hooks/use-export";
import { useEpisodes, useSeries, useSeriesJobPolling } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import {
  compilationRenderJob,
  completedEpisodes,
  latestZipJob,
  numberEpisodes,
} from "@/lib/export";

const DEFAULT_TITLE_CARD_SECONDS = 3;
const CLOCK_INTERVAL_MS = 60_000;

/** The series Export tab: the ZIP of completed episodes and the compilations, with the
 * progress of their jobs (polled every 2 s while any runs). */
export function SeriesExport({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const { data: series } = useSeries(seriesId);
  const episodesQuery = useEpisodes(seriesId);
  const { compilations, error, refetch, isPending } = useCompilations(seriesId);
  const { activeJobs } = useSeriesJobPolling(seriesId);
  const seriesJobs = useSeriesJobs(seriesId);
  const create = useCreateCompilation(seriesId);
  const [isCreating, setIsCreating] = useState(false);
  const now = useNow();

  // The newest ZIP job: its live copy while it runs, then its final one from the recent list
  // (a finished series job refetches everything under the series, that list included).
  const zipJob = latestZipJob(activeJobs) ?? latestZipJob(seriesJobs.data ?? []);

  if (error || episodesQuery.error) {
    return (
      <StageLoadError
        error={error ?? episodesQuery.error}
        onRetry={() => {
          void refetch();
          void episodesQuery.refetch();
        }}
      />
    );
  }

  const episodes = numberEpisodes(episodesQuery.data ?? []);
  const completed = completedEpisodes(episodesQuery.data ?? []);
  const aspectRatio: AspectRatio = series?.aspect_ratio === "9:16" ? "9:16" : "16:9";

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-1">
        <h2 className="sr-only">{messages.export.heading}</h2>
        <p className="text-sm text-muted-strong">{messages.export.intro}</p>
      </div>

      <ZipExportCard
        seriesId={seriesId}
        completedCount={completed.length}
        latestJob={zipJob}
        now={now}
      />

      <section aria-labelledby="compilations-heading" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h2 id="compilations-heading" className="text-lg font-semibold">
              {messages.export.compilationsTitle}
            </h2>
            <p className="text-sm text-muted-strong">{messages.export.compilationsIntro}</p>
          </div>
          {!isCreating && (
            <Button
              variant="primary"
              onClick={() => setIsCreating(true)}
              disabled={completed.length === 0}
            >
              {messages.export.newCompilation}
            </Button>
          )}
        </div>
        {completed.length === 0 && !isCreating && (
          <p className="text-sm text-muted-strong">{messages.export.noCompletedEpisodes}</p>
        )}
        {isCreating && (
          <section className="flex flex-col gap-4 border-y border-border py-5">
            <h3 className="text-base font-semibold">{messages.export.newCompilation}</h3>
            <CompilationEditor
              episodes={episodes}
              initial={{
                title: "",
                project_ids: completed.map(({ episode }) => episode.id),
                has_title_cards: true,
                title_card_seconds: DEFAULT_TITLE_CARD_SECONDS,
              }}
              submitLabel={messages.export.create}
              isSubmitting={create.isPending}
              onSubmit={(values) =>
                create.mutate(values, {
                  onSuccess: () => setIsCreating(false),
                })
              }
              onCancel={() => {
                create.reset();
                setIsCreating(false);
              }}
            />
            {create.error && <ErrorAlert error={create.error} onDismiss={() => create.reset()} />}
          </section>
        )}
        {!isPending && compilations.length === 0 && !isCreating && completed.length > 0 && (
          <EmptyState hasZoe body={messages.export.compilationsEmpty} />
        )}
        <ul className="flex flex-col gap-4">
          {compilations.map((compilation) => (
            <li key={compilation.id}>
              <CompilationCard
                compilation={compilation}
                episodes={episodes}
                aspectRatio={aspectRatio}
                renderJob={compilationRenderJob(compilation, activeJobs)}
              />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

/** The current time, updated every minute (whether a ZIP is still kept). */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), CLOCK_INTERVAL_MS);
    return () => clearInterval(timer);
  }, []);
  return now;
}
