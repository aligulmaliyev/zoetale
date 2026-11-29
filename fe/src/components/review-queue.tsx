"use client";

import Link from "next/link";

import { EmptyState } from "@/components/ui/empty-state";
import { MediaFrame } from "@/components/media-frame";
import { StageBadge } from "@/components/stage-badge";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useReviewQueue } from "@/hooks/use-project";
import { useSeriesList } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectSummary } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/** The page where a project's waiting items are: its current stage (render once completed). */
function reviewHref(project: ProjectSummary): string {
  const stage = project.stage === "completed" ? "render" : project.stage;
  return routes.project(project.id).page(stage);
}

/** Everything that waits for the user, across narration projects and episodes; hidden when
 * nothing does, unless it is the page itself (`emptyText`, no heading of its own). */
export function ReviewQueue({ emptyText }: { emptyText?: string } = {}) {
  const messages = useMessages();
  const queue = useReviewQueue();
  const series = useSeriesList();
  const isPage = emptyText !== undefined;

  if (!queue.data || queue.data.length === 0) {
    return isPage && queue.data ? <EmptyState hasZoe body={emptyText} /> : null;
  }
  const seriesTitles = new Map((series.data ?? []).map((item) => [item.id, item.title]));

  return (
    <section
      aria-labelledby={isPage ? undefined : "review-queue-heading"}
      className="flex flex-col gap-4"
    >
      <div className={isPage ? "hidden" : undefined}>
        <h2
          id="review-queue-heading"
          className="flex items-center gap-2 font-display text-xl font-semibold tracking-tight"
        >
          <span aria-hidden="true" className="size-2 rounded-pill bg-accent" />
          {messages.reviewQueue.title}
        </h2>
        <p className="mt-1 text-sm text-muted-strong">{messages.reviewQueue.intro}</p>
      </div>
      <ul className="flex flex-col divide-y divide-border overflow-hidden rounded-card border border-border bg-surface">
        {queue.data.map((project) => (
          <li key={project.id}>
            <Link
              href={reviewHref(project)}
              aria-label={messages.reviewQueue.open(project.title)}
              className={`flex items-center gap-4 px-4 py-3 hover:bg-surface-subtle ${FOCUS_RING}`}
            >
              <MediaFrame
                hasMarks={false}
                className="flex aspect-video w-20 shrink-0 items-center justify-center rounded-[4px]"
              >
                {project.thumbnail_url ? (
                  <MediaImage
                    fileUrl={project.thumbnail_url}
                    alt=""
                    sizes="80px"
                    isThumbnail
                    isEager
                    className="size-full object-cover"
                  />
                ) : (
                  <Icon name="film" className="size-4 text-media-foreground/40" />
                )}
              </MediaFrame>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="truncate font-medium">{project.title}</span>
                {project.series_id && (
                  <span className="truncate text-xs text-muted">
                    {seriesTitles.get(project.series_id) ?? ""}
                  </span>
                )}
              </span>
              <span className="hidden sm:block">
                <StageBadge stage={project.stage} />
              </span>
              <span className="inline-flex shrink-0 items-center gap-2 rounded-pill bg-accent px-3 py-0.5 text-xs font-semibold text-accent-contrast-foreground">
                {messages.projectList.reviewCount(project.review_count)}
              </span>
              <Icon name="chevronRight" className="size-4 text-muted" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
