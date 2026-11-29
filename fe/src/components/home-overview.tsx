"use client";

import { Price } from "@/components/credits";
import { ErrorState } from "@/components/error-state";
import { useQueries } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState, type RefObject } from "react";

import { BackendHealth } from "@/components/backend-health";
import { SpendingPanel } from "@/components/account-spending";
import { ActiveJobList, EventList } from "@/components/running-jobs-list";
import { StageTrack } from "@/components/stage-track";
import { Alert } from "@/components/ui/alert";
import { buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { Zoe } from "@/components/zoe";
import {
  useAccountEvents,
  useAccountJobs,
  useAccountOverview,
  useAccountSpending,
  useAllProjects,
  type SectionLoadError,
} from "@/hooks/use-activity";
import { useSeriesList } from "@/hooks/use-series";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { formatDate, formatTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Locale } from "@/i18n/locales";
import { isNotableEvent, jobHref, unstableNetworkEventIds } from "@/lib/account-jobs";
import { getProjectSpending, type ProjectCountsRead, type ProjectSummary } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { routes } from "@/lib/routes";

const SHOWN_PROJECTS = 12;
const CARDS_VIEW_KEY = "home.projects.cards";

const SHOWN_EVENTS = 10;

type Filter = "all" | "inProgress" | "completed" | "stale" | "failed";

function projectHref(project: ProjectSummary): string {
  const stage = project.stage === "completed" ? "render" : project.stage;
  return routes.project(project.id).page(stage);
}

/** Today's changes by their time, older ones by their day. */
function formatUpdated(value: string, locale: Locale): string {
  const date = new Date(value);
  return date.toDateString() === new Date().toDateString()
    ? formatTime(date, locale)
    : formatDate(value, locale);
}

/** The home page: what needs the user (counts across all their work; stale and failed
 * filter the list below), every project and episode, quick starts, and the activity column
 * (running jobs, recent events, this month's spending). */
export function HomeOverview() {
  const messages = useMessages();
  const { projects, seriesTitles, episodeNumbers, isPending, loadError } = useAllProjects();
  const overview = useAccountOverview();
  const { active, loadError: jobsError } = useAccountJobs();
  const { events, loadError: eventsError } = useAccountEvents();
  // M37: several network failures at once become one banner.
  const unstableIds = unstableNetworkEventIds(events);
  const spending = useAccountSpending();
  const [filter, setFilter] = useState<Filter>("all");
  const projectsRef = useRef<HTMLElement>(null);
  const counts = overview.data;
  const attention = new Map(
    (counts?.projects ?? []).map((item) => [item.project_id, item] as const),
  );

  function showFiltered(next: Filter) {
    setFilter(next);
    projectsRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
    projectsRef.current?.focus({ preventScroll: true });
  }

  return (
    <div className="flex flex-1 flex-col xl:flex-row">
      <main
        id="main"
        tabIndex={-1}
        className="flex min-w-0 flex-1 flex-col gap-4 p-4 focus:outline-none"
      >
        <h1 className="sr-only">{messages.nav.home}</h1>
        {!isPending && !loadError && projects.length === 0 && <Welcome />}
        <section aria-label={messages.home.needsYou}>
          {overview.error && !counts && (
            <SectionError
              error={overview.error}
              retry={() => void overview.refetch()}
              isRetrying={overview.isFetching}
            />
          )}
          <ul className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            <NeedTile
              href={routes.review}
              tone="bg-accent"
              label={messages.home.tiles.review}
              count={counts?.review ?? null}
            />
            <NeedTile
              onClick={() => showFiltered("stale")}
              isPressed={filter === "stale"}
              tone="bg-stale"
              label={messages.home.tiles.stale}
              count={counts?.stale ?? null}
            />
            <NeedTile
              onClick={() => showFiltered("failed")}
              isPressed={filter === "failed"}
              tone="bg-danger"
              label={messages.home.tiles.failed}
              count={counts?.failed ?? null}
            />
            <NeedTile
              href={active[0] ? jobHref(active[0]) : null}
              tone="bg-info"
              label={messages.home.tiles.running}
              count={counts ? active.length : null}
            />
          </ul>
        </section>

        {loadError && (
          <div className="rounded-card border border-border bg-surface-subtle px-4 py-2">
            <SectionError {...loadError} />
          </div>
        )}
        <ProjectsSection
          sectionRef={projectsRef}
          projects={projects}
          seriesTitles={seriesTitles}
          episodeNumbers={episodeNumbers}
          attention={attention}
          filter={filter}
          onFilterChange={setFilter}
          isPending={isPending}
        />

        <QuickStart projects={projects} />
      </main>

      <aside
        aria-label={messages.home.activity}
        className="flex flex-col gap-4 border-t border-divider bg-panel p-4 xl:w-80 xl:shrink-0 xl:border-t-0 xl:border-l"
      >
        <section aria-labelledby="home-jobs" className="flex flex-col gap-2">
          <h2 id="home-jobs" className="text-xs font-medium text-muted">
            {messages.accountJobs.activeTitle}
          </h2>
          {jobsError ? <SectionError {...jobsError} /> : <ActiveJobList jobs={active} />}
        </section>
        <section aria-labelledby="home-events" className="flex flex-col gap-1">
          <h2 id="home-events" className="text-xs font-medium text-muted">
            {messages.home.recentEvents}
          </h2>
          {unstableIds.size > 0 && (
            <Alert tone="warning" title={messages.home.unstableNetworkTitle}>
              {messages.home.unstableNetwork(unstableIds.size)}
            </Alert>
          )}
          {eventsError ? (
            <SectionError {...eventsError} />
          ) : (
            <EventList
              events={events.filter((event) => isNotableEvent(event) && !unstableIds.has(event.id))}
              limit={SHOWN_EVENTS}
            />
          )}
        </section>
        <section
          aria-labelledby="home-spent"
          className="flex flex-col gap-2 border-t border-divider pt-3"
        >
          <h2 id="home-spent" className="sr-only">
            {messages.accountSpend.title}
          </h2>
          {spending.error && !spending.data ? (
            <SectionError
              error={spending.error}
              retry={() => void spending.refetch()}
              isRetrying={spending.isFetching}
            />
          ) : (
            <SpendingPanel spending={spending.data} />
          )}
        </section>
        <div className="mt-auto border-t border-divider pt-3 text-xs">
          <BackendHealth />
        </div>
      </aside>
    </div>
  );
}

/** M41: one panel failed to load; the rest of Home keeps working. */
function SectionError({ error, retry, isRetrying }: SectionLoadError) {
  return <ErrorState variant="section" error={error} onRetry={retry} isRetrying={isRetrying} />;
}

function NeedTile({
  href = null,
  onClick,
  isPressed,
  tone,
  label,
  count,
}: {
  href?: string | null;
  onClick?: () => void;
  isPressed?: boolean;
  tone: string;
  label: string;
  count: number | null;
}) {
  const body = (
    <>
      <span aria-hidden="true" className={`size-2 shrink-0 rounded-pill ${tone}`} />
      <span className="min-w-0 truncate">{label}</span>
      <b className="timecode ml-auto font-medium">{count ?? "–"}</b>
    </>
  );
  const classes =
    "flex h-11 w-full items-center gap-3 rounded-card border border-border bg-surface-subtle px-3 text-left text-sm";
  return (
    <li>
      {onClick ? (
        <button
          type="button"
          aria-pressed={isPressed}
          onClick={onClick}
          className={`${classes} hover:border-border-strong aria-pressed:border-border-strong aria-pressed:bg-surface-pressed ${FOCUS_RING}`}
        >
          {body}
        </button>
      ) : href ? (
        <Link href={href} className={`${classes} hover:border-border-strong ${FOCUS_RING}`}>
          {body}
        </Link>
      ) : (
        <div className={classes}>{body}</div>
      )}
    </li>
  );
}

function matchesFilter(
  project: ProjectSummary,
  filter: Filter,
  attention: Map<string, ProjectCountsRead>,
): boolean {
  switch (filter) {
    case "all":
      return true;
    case "completed":
      return project.stage === "completed";
    case "inProgress":
      return project.stage !== "completed";
    case "stale":
      return (attention.get(project.id)?.stale ?? 0) > 0;
    case "failed":
      return (attention.get(project.id)?.failed ?? 0) > 0;
  }
}

function ProjectsSection({
  sectionRef,
  projects,
  seriesTitles,
  episodeNumbers,
  attention,
  filter,
  onFilterChange: setFilter,
  isPending,
}: {
  sectionRef: RefObject<HTMLElement | null>;
  projects: ProjectSummary[];
  seriesTitles: Map<string, string>;
  episodeNumbers: Map<string, number>;
  attention: Map<string, ProjectCountsRead>;
  filter: Filter;
  onFilterChange: (filter: Filter) => void;
  isPending: boolean;
}) {
  const messages = useMessages();
  const { locale } = useLocale();
  const [isCards, setIsCards] = useStoredFlag(CARDS_VIEW_KEY, false);

  const shown = projects
    .filter((project) => matchesFilter(project, filter, attention))
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .slice(0, SHOWN_PROJECTS);

  const spending = useQueries({
    queries: shown.map((project) => ({
      queryKey: queryKeys.projectSpending(project.id),
      queryFn: () => getProjectSpending(project.id),
      staleTime: 120_000,
    })),
  });

  function seriesLabel(project: ProjectSummary): string {
    if (!project.series_id) {
      return "—";
    }
    const title = seriesTitles.get(project.series_id) ?? "";
    const number = episodeNumbers.get(project.id);
    return number ? messages.home.episodeOf(title, number) : title;
  }

  function stageLabel(project: ProjectSummary) {
    const name = messages.stage[project.stage];
    if (project.stage === "completed") {
      return <span className="text-success">{name}</span>;
    }
    if (project.review_count > 0) {
      return <span className="text-accent">{messages.home.stageWaiting(name)}</span>;
    }
    return <span className="text-muted-strong">{name}</span>;
  }

  const filters: Filter[] = ["all", "inProgress", "completed", "stale", "failed"];

  return (
    <section
      ref={sectionRef}
      tabIndex={-1}
      aria-labelledby="home-projects"
      className="scroll-mt-14 overflow-hidden rounded-card border border-divider bg-surface focus:outline-none"
    >
      <div className="flex min-h-10 flex-wrap items-center gap-x-2 gap-y-1 border-b border-divider px-3 py-1.5">
        <h2 id="home-projects" className="text-sm font-semibold">
          {messages.home.projects}
        </h2>
        <span className="timecode text-xs text-muted">· {projects.length}</span>
        <div
          role="group"
          aria-label={messages.home.filter}
          className="flex flex-wrap gap-0.5 sm:ml-3"
        >
          {filters.map((item) => (
            <button
              key={item}
              type="button"
              aria-pressed={filter === item}
              onClick={() => setFilter(item)}
              className={`h-control-sm rounded-control px-3 text-xs font-medium ${FOCUS_RING} ${
                filter === item
                  ? "bg-surface-pressed text-foreground"
                  : "text-muted hover:text-foreground"
              }`}
            >
              {messages.home.filters[item]}
            </button>
          ))}
        </div>
        <div role="group" aria-label={messages.home.view} className="ml-auto flex gap-0.5">
          <ViewButton
            icon="list"
            label={messages.home.table}
            isPressed={!isCards}
            onClick={() => setIsCards(false)}
          />
          <ViewButton
            icon="grid"
            label={messages.home.cards}
            isPressed={isCards}
            onClick={() => setIsCards(true)}
          />
        </div>
      </div>

      {isPending ? (
        <ProjectsSkeleton isCards={isCards} label={messages.home.loading} />
      ) : shown.length === 0 ? (
        <p className="px-3 py-6 text-sm text-muted">
          {projects.length === 0 ? messages.home.empty : messages.home.emptyFilter}
        </p>
      ) : isCards ? (
        <ul className="grid grid-cols-2 gap-3 p-3 md:grid-cols-3 2xl:grid-cols-4">
          {shown.map((project) => (
            <li key={project.id}>
              <Link
                href={projectHref(project)}
                className={`flex flex-col gap-2 rounded-card border border-border bg-surface-subtle p-2 hover:border-border-strong ${FOCUS_RING}`}
              >
                <Thumbnail project={project} className="aspect-video w-full" sizes="240px" />
                <span className="truncate text-sm font-medium">{project.title}</span>
                <span className="truncate text-xs text-muted">{seriesLabel(project)}</span>
                <StageTrack stage={project.stage} className="w-full" />
                <span className="text-xs">{stageLabel(project)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <div className="relative overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-xs text-muted">
                <th scope="col" className="h-7.5 w-13 border-b border-divider px-3 font-medium">
                  <span className="sr-only">{messages.home.columns.thumbnail}</span>
                </th>
                <Th>{messages.home.columns.title}</Th>
                <Th>{messages.home.columns.series}</Th>
                <Th className="w-44">{messages.home.columns.stage}</Th>
                <Th>{messages.home.columns.scenes}</Th>
                <Th className="text-right">{messages.home.columns.spent}</Th>
                <Th className="text-right">{messages.home.columns.updated}</Th>
              </tr>
            </thead>
            <tbody>
              {shown.map((project, index) => {
                const spent = spending[index]?.data?.spent_usd;
                return (
                  <tr key={project.id} className="group">
                    <Td>
                      <Thumbnail project={project} className="h-7 w-10.5" sizes="42px" />
                    </Td>
                    <Td className="max-w-72">
                      <Link
                        href={projectHref(project)}
                        className={`block truncate rounded-control font-medium text-foreground hover:underline ${FOCUS_RING}`}
                      >
                        {project.title}
                      </Link>
                    </Td>
                    <Td className="max-w-56 truncate text-muted">{seriesLabel(project)}</Td>
                    <Td>
                      <span className="flex items-center gap-2">
                        <StageTrack stage={project.stage} className="w-20 shrink-0" />
                        <span className="truncate text-xs">{stageLabel(project)}</span>
                      </span>
                    </Td>
                    <Td className="timecode text-muted-strong">{project.scene_count}</Td>
                    <Td className="timecode text-right text-muted-strong">
                      {spent === undefined ? "–" : <Price usd={spent} />}
                    </Td>
                    <Td className="text-right text-xs text-muted">
                      {formatUpdated(project.updated_at, locale)}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {projects.length > SHOWN_PROJECTS && (
        <div className="border-t border-divider px-3 py-2">
          <Link
            href={routes.projects}
            className={`inline-flex items-center gap-1 rounded-control text-xs font-medium text-muted-strong hover:text-foreground ${FOCUS_RING}`}
          >
            {messages.home.viewAll}
            <Icon name="arrowRight" className="size-3" />
          </Link>
        </div>
      )}
    </section>
  );
}

/** M36: rows (or cards) shaped like the projects list while it loads. */
function ProjectsSkeleton({ isCards, label }: { isCards: boolean; label: string }) {
  const rows = Array.from({ length: 5 }, (_, index) => index);
  return (
    <div role="status" aria-label={label} className="motion-safe:animate-pulse">
      {isCards ? (
        <ul
          aria-hidden="true"
          className="grid grid-cols-2 gap-3 p-3 md:grid-cols-3 2xl:grid-cols-4"
        >
          {rows.slice(0, 4).map((row) => (
            <li key={row} className="flex flex-col gap-2 rounded-card border border-border p-2">
              <span className="aspect-video w-full rounded-control bg-surface-subtle" />
              <span className="h-3 w-3/4 rounded-pill bg-surface-subtle" />
              <span className="h-2 w-1/2 rounded-pill bg-surface-subtle" />
            </li>
          ))}
        </ul>
      ) : (
        <ul aria-hidden="true" className="flex flex-col">
          {rows.map((row) => (
            <li key={row} className="flex h-row items-center gap-3 border-b border-divider px-3">
              <span className="h-7 w-10.5 shrink-0 rounded-control bg-surface-subtle" />
              <span className="h-3 w-48 rounded-pill bg-surface-subtle" />
              <span className="h-3 w-24 rounded-pill bg-surface-subtle" />
              <span className="ml-auto h-3 w-16 rounded-pill bg-surface-subtle" />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Th({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <th
      scope="col"
      className={`h-7.5 border-b border-divider px-3 font-medium whitespace-nowrap ${className}`}
    >
      {children}
    </th>
  );
}

function Td({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <td
      className={`h-10 border-b border-divider/70 px-3 whitespace-nowrap group-last:border-b-0 group-hover:bg-surface-subtle ${className}`}
    >
      {children}
    </td>
  );
}

function ViewButton({
  icon,
  label,
  isPressed,
  onClick,
}: {
  icon: IconName;
  label: string;
  isPressed: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={isPressed}
      onClick={onClick}
      className={`flex size-control-sm items-center justify-center rounded-control ${FOCUS_RING} ${
        isPressed ? "bg-surface-pressed text-foreground" : "text-muted hover:text-foreground"
      }`}
    >
      <Icon name={icon} className="size-3.5" />
    </button>
  );
}

function Thumbnail({
  project,
  className,
  sizes,
}: {
  project: ProjectSummary;
  className: string;
  sizes: string;
}) {
  return (
    <span
      className={`flex shrink-0 items-center justify-center overflow-hidden rounded-[4px] bg-media ${className}`}
    >
      {project.thumbnail_url ? (
        <MediaImage
          fileUrl={project.thumbnail_url}
          alt=""
          sizes={sizes}
          isThumbnail
          isEager
          className="size-full object-cover"
        />
      ) : (
        <Icon name="film" className="size-3.5 text-media-foreground/40" />
      )}
    </span>
  );
}

/** M45: the first visit, before any project: Zoe says hello and points at the first video. */
function Welcome() {
  const messages = useMessages();
  const text = messages.home.welcome;
  return (
    <section
      aria-labelledby="home-welcome"
      className="flex flex-col items-center gap-4 rounded-card border border-border bg-surface p-5 text-center sm:flex-row sm:text-left"
    >
      <Zoe pose="hello" size={96} className="max-sm:size-20!" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <h2 id="home-welcome" className="font-display text-lg font-semibold tracking-[-0.02em]">
          {text.title}
        </h2>
        <p className="max-w-xl text-sm text-muted-strong">{text.body}</p>
      </div>
      <Link href={routes.newProject} className={buttonClasses("primary")}>
        <Icon name="plus" />
        {text.action}
      </Link>
    </section>
  );
}

function QuickStart({ projects }: { projects: ProjectSummary[] }) {
  const messages = useMessages();
  const series = useSeriesList();
  const starts = messages.home.starts;
  const latestSeries = [...(series.data ?? [])].sort((a, b) =>
    b.updated_at.localeCompare(a.updated_at),
  )[0];
  const finished = projects
    .filter((project) => project.stage === "completed" && !project.series_id)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];

  return (
    <section aria-labelledby="home-start" className="flex flex-col gap-2">
      <h2 id="home-start" className="text-xs font-medium text-muted">
        {messages.home.quickStart}
      </h2>
      <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <StartTile href={routes.newProject} icon="mic" {...starts.narration} />
        <StartTile
          href={latestSeries ? routes.series(latestSeries.id).newEpisode : routes.newSeries}
          icon="users"
          {...starts.episode}
        />
        <StartTile href={routes.newProject} icon="script" {...starts.ownScript} />
        <StartTile
          href={finished ? routes.project(finished.id).render : null}
          icon="scissors"
          title={starts.shorts.title}
          description={finished ? starts.shorts.description : starts.shortsUnavailable}
        />
      </ul>
    </section>
  );
}

function StartTile({
  href,
  icon,
  title,
  description,
}: {
  href: string | null;
  icon: IconName;
  title: string;
  description: string;
}) {
  const body = (
    <>
      <Icon name={icon} className="size-4 text-info-strong" />
      <span className="flex min-w-0 flex-col">
        <span className="truncate text-sm font-semibold">{title}</span>
        <span className="truncate text-xs text-muted">{description}</span>
      </span>
    </>
  );
  const classes =
    "flex h-row-lg items-center gap-3 rounded-card border border-border bg-surface-subtle px-3";
  return (
    <li>
      {href ? (
        <Link href={href} className={`${classes} hover:border-border-strong ${FOCUS_RING}`}>
          {body}
        </Link>
      ) : (
        <div aria-disabled="true" className={`${classes} opacity-60`}>
          {body}
        </div>
      )}
    </li>
  );
}
