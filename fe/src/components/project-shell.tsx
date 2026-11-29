"use client";

import { useRouter, useSelectedLayoutSegment } from "next/navigation";
import { useState, type ReactNode } from "react";

import { ReopenEpisode } from "@/components/reopen-episode";
import { GenerationActivity } from "@/components/generation-activity";
import { ProjectTimeline } from "@/components/project-timeline";
import { ShortcutsDialog } from "@/components/shortcuts-dialog";
import { SpendingSummary } from "@/components/spending-summary";
import { FinishEstimate, PlayAllButton } from "@/components/stage-bar-extras";
import { StageBadge } from "@/components/stage-badge";
import {
  PIPELINE_STAGES,
  StageStepper,
  isStageOpen,
  stageCounts,
  type PipelineStage,
} from "@/components/stage-stepper";
import { GuardedLink, UnsavedChangesProvider, useConfirmLeave } from "@/components/unsaved-changes";
import { WORKSPACE_MEDIA_QUERY } from "@/components/stage-workspace";
import { StageLoadError } from "@/components/stage-layout";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { type ProjectRead } from "@/lib/api-client";
import { projectReviewCount } from "@/lib/pending";
import { useProjectSpending } from "@/hooks/use-animation";
import { useTitleBadge } from "@/hooks/use-job-notifications";
import { useJobPolling } from "@/hooks/use-job-polling";
import { useMediaQuery } from "@/hooks/use-media-query";
import { usePageCommands, type PageCommand } from "@/hooks/use-page-commands";
import { useReviewShortcuts } from "@/hooks/use-review-shortcuts";
import { useProject } from "@/hooks/use-project";
import { useSeries } from "@/hooks/use-series";
import { routes } from "@/lib/routes";

function toPipelineStage(segment: string | null): PipelineStage | null {
  return PIPELINE_STAGES.find((stage) => stage === segment) ?? null;
}

/** Stages laid out edge to edge on wide screens: a full-height workspace with its own scene
 * list, timeline, and activity (or, before it can be used, its own margins). */
const WORKSPACE_STAGES: readonly PipelineStage[] = [
  "script",
  "storyboard",
  "voiceover",
  "animation",
  "render",
];

/**
 * The edit suite of one project: a 40 px bar with the way back, the five stages (with what is
 * approved of each), and the spending; then the stage page. Stages that are not a workspace
 * also get what is generating and the film strip of the scenes.
 */
const STAGE_ICONS: Record<PipelineStage, IconName> = {
  script: "script",
  storyboard: "image",
  voiceover: "mic",
  animation: "clapper",
  render: "render",
};

/** Offers the project's other open stages to the ⌘K palette (asking first when the page
 * has unsaved edits, as the stage links do). Renders nothing. */
function ProjectCommands({
  project,
  activeStage,
}: {
  project: ProjectRead;
  activeStage: PipelineStage | null;
}) {
  const messages = useMessages();
  const router = useRouter();
  const confirmLeave = useConfirmLeave();
  usePageCommands(
    PIPELINE_STAGES.filter(
      (stage) => stage !== activeStage && isStageOpen(stage, project.stage),
    ).map((stage): PageCommand => ({
      id: `stage:${stage}`,
      group: "project",
      label: messages.commands.goToStage(messages.stage[stage]),
      icon: STAGE_ICONS[stage],
      run: () => {
        if (confirmLeave()) {
          router.push(routes.project(project.id).page(stage));
        }
      },
    })),
  );
  return null;
}

export function ProjectShell({ projectId, children }: { projectId: string; children: ReactNode }) {
  const messages = useMessages();
  const { data: project, error, refetch } = useProject(projectId);
  const activeStage = toPipelineStage(useSelectedLayoutSegment());
  const seriesId = project?.series_id ?? null;
  const series = useSeries(seriesId);
  const spending = useProjectSpending(projectId);
  const { activeJobs } = useJobPolling(projectId);
  const [isShortcutsOpen, setIsShortcutsOpen] = useState(false);
  useReviewShortcuts({ onHelp: () => setIsShortcutsOpen(true) });
  useTitleBadge(
    project ? `${project.title} · ${messages.app.name}` : null,
    project ? projectReviewCount(project) : 0,
  );
  const isWide = useMediaQuery(WORKSPACE_MEDIA_QUERY);
  const isWorkspace = isWide && activeStage !== null && WORKSPACE_STAGES.includes(activeStage);
  const content = error ? (
    <ProjectLoadError error={error} onRetry={() => void refetch()} />
  ) : (
    children
  );

  return (
    <UnsavedChangesProvider>
      {project && <ProjectCommands project={project} activeStage={activeStage} />}
      <div className="flex min-h-0 flex-1 flex-col">
        <header className="sticky top-10 z-10 flex h-10 shrink-0 items-center gap-2 border-b border-divider bg-panel px-2 sm:px-3">
          <GuardedLink
            href={seriesId ? routes.series(seriesId).episodes : routes.projects}
            className={`flex h-control max-w-48 shrink-0 items-center gap-1 rounded-control px-2 text-xs text-muted hover:text-foreground ${FOCUS_RING}`}
          >
            <Icon name="chevronLeft" className="size-3.5 shrink-0" />
            <span className="truncate">
              {seriesId
                ? series.data
                  ? messages.episode.backToSeries(series.data.title)
                  : messages.episode.backToSeriesLoading
                : messages.project.allProjects}
            </span>
          </GuardedLink>
          <span aria-hidden="true" className="h-4 w-px shrink-0 bg-divider" />
          {project ? (
            <>
              <h1 className="sr-only">{project.title}</h1>
              <StageStepper
                projectId={projectId}
                projectStage={project.stage}
                activeStage={activeStage}
                counts={stageCounts(project)}
              />
              <div className="ml-auto hidden shrink-0 items-center gap-3 text-xs text-muted md:flex">
                {project.stage === "completed" && <StageBadge stage={project.stage} />}
                {/* The workspace's extras; the card pages below 1024 px show the cost and the
                    timeline preview themselves, and the stages need the room. */}
                <div className="hidden items-center gap-3 lg:flex">
                  {activeStage === "animation" && <FinishEstimate project={project} />}
                  <PlayAllButton project={project} />
                </div>
                <span className="timecode hidden xl:inline">
                  {messages.projectList.sceneCount(project.scenes.length)} · {project.aspect_ratio}
                </span>
                <SpendingSummary spending={spending.data} />
                <button
                  type="button"
                  onClick={() => setIsShortcutsOpen(true)}
                  aria-label={messages.shortcuts.open}
                  title={messages.shortcuts.open}
                  className={`inline-flex rounded-control p-1 text-muted hover:text-foreground ${FOCUS_RING}`}
                >
                  <Icon name="keyboard" className="size-4" />
                </button>
              </div>
            </>
          ) : (
            !error && <div className="h-5 w-72 animate-pulse rounded-control bg-surface-subtle" />
          )}
        </header>

        {isWorkspace ? (
          <>
            {project?.format === "cartoon" && (
              <div className="px-3 pt-2 empty:hidden">
                <ReopenEpisode project={project} />
              </div>
            )}
            <main
              id="main"
              tabIndex={-1}
              className="flex min-h-0 flex-1 flex-col focus:outline-none"
            >
              {error ? <div className="p-4">{content}</div> : content}
            </main>
          </>
        ) : (
          <div className="mx-auto flex w-full max-w-[1400px] flex-1 flex-col gap-5 px-4 py-5 sm:px-6 lg:px-8">
            {project?.format === "cartoon" && <ReopenEpisode project={project} />}
            {project && <GenerationActivity jobs={activeJobs} />}
            {project && <ProjectTimeline project={project} />}
            <main id="main" tabIndex={-1} className="flex flex-col focus:outline-none">
              {content}
            </main>
          </div>
        )}
        <ShortcutsDialog
          isOpen={isShortcutsOpen}
          stage={activeStage}
          isWorkspace={isWorkspace}
          isEpisode={project?.format === "cartoon"}
          onClose={() => setIsShortcutsOpen(false)}
        />
      </div>
    </UnsavedChangesProvider>
  );
}

/** M41: a deleted (or never existing) one gets the not-found card, a failure its own state. */
function ProjectLoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return <StageLoadError error={error} onRetry={onRetry} />;
}
