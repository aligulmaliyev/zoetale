"use client";

import Link from "next/link";
import { useState } from "react";

import { BulkDeleteDialog, DeletionResultAlert, DeletionSize } from "@/components/deletion-dialogs";
import { MediaFrame } from "@/components/media-frame";
import { CardCheckbox, SelectionBar } from "@/components/selection-bar";
import { StageBadge } from "@/components/stage-badge";
import { StageTrack } from "@/components/stage-track";
import { ErrorAlert } from "@/components/ui/alert";
import { EmptyState } from "@/components/ui/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Icon, type IconName } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useDeleteProject, useProjects } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { DeletionResult, ProjectStage, ProjectSummary } from "@/lib/api-client";
import { toggled, toggledAll } from "@/lib/deletion";
import { routes } from "@/lib/routes";

const STAGE_ICONS: Record<ProjectStage, IconName> = {
  script: "script",
  storyboard: "image",
  voiceover: "mic",
  animation: "clapper",
  render: "render",
  completed: "checkCircle",
};

/** Narration projects as clip cards, newest first; `limit` shows only the most recent. The
 * full list (no `limit`) can select projects and delete them together. */
export function ProjectList({ limit }: { limit?: number }) {
  const messages = useMessages();
  const { data: projects, isPending, error, refetch } = useProjects();
  const deleteProject = useDeleteProject();
  const [projectToDelete, setProjectToDelete] = useState<ProjectSummary | null>(null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [isBulkOpen, setIsBulkOpen] = useState(false);
  const [bulkResult, setBulkResult] = useState<DeletionResult | null>(null);
  const canSelect = limit === undefined;

  if (isPending) {
    return (
      <div aria-hidden="true" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
        {[0, 1, 2].map((index) => (
          <Card key={index} className="h-72 animate-pulse" />
        ))}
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

  const shown = limit === undefined ? projects : projects.slice(0, limit);
  const chosen = projects.filter((project) => selected.has(project.id));

  return (
    <div className="flex flex-col gap-4">
      {deleteProject.error && (
        <ErrorAlert error={deleteProject.error} onDismiss={() => deleteProject.reset()} />
      )}
      {bulkResult && (
        <DeletionResultAlert result={bulkResult} onDismiss={() => setBulkResult(null)} />
      )}
      {canSelect && projects.length > 0 && (
        <SelectionBar
          selectedCount={chosen.length}
          totalCount={projects.length}
          onToggleAll={() =>
            setSelected(
              toggledAll(
                selected,
                projects.map((project) => project.id),
              ),
            )
          }
          onClear={() => setSelected(new Set())}
          onDelete={() => setIsBulkOpen(true)}
        />
      )}
      {projects.length === 0 ? (
        <EmptyProjects />
      ) : (
        <ul className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((project) => (
            <li key={project.id}>
              <ProjectCard
                project={project}
                isDeleting={deleteProject.isPending && deleteProject.variables === project.id}
                onDelete={() => setProjectToDelete(project)}
                selection={
                  canSelect
                    ? {
                        isChecked: selected.has(project.id),
                        onToggle: () => setSelected(toggled(selected, project.id)),
                      }
                    : null
                }
              />
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        isOpen={projectToDelete !== null}
        title={messages.projectList.deleteTitle}
        confirmLabel={messages.common.delete}
        onConfirm={() => {
          if (projectToDelete) {
            deleteProject.mutate(projectToDelete.id);
          }
          setProjectToDelete(null);
        }}
        onCancel={() => setProjectToDelete(null)}
      >
        {projectToDelete && messages.projectList.deleteBody(projectToDelete.title)}
        {projectToDelete && (
          <DeletionSize item={{ type: "project", id: projectToDelete.id }} isOpen />
        )}
      </ConfirmDialog>
      <BulkDeleteDialog
        isOpen={isBulkOpen}
        items={chosen.map((project) => ({
          type: "project",
          id: project.id,
          name: project.title,
        }))}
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

function ProjectCard({
  project,
  isDeleting,
  onDelete,
  selection,
}: {
  project: ProjectSummary;
  isDeleting: boolean;
  onDelete: () => void;
  selection: { isChecked: boolean; onToggle: () => void } | null;
}) {
  const messages = useMessages();
  const isCompleted = project.stage === "completed";
  const isPortrait = project.aspect_ratio === "9:16";
  const href = isCompleted ? routes.project(project.id).render : routes.project(project.id).root;

  return (
    <Card className="group relative flex h-full flex-col overflow-hidden transition-[border-color,box-shadow] duration-200 focus-within:border-border-strong hover:border-border-strong hover:shadow-mid motion-reduce:transition-none">
      <MediaFrame className="flex aspect-video items-center justify-center border-b border-border">
        <div
          className={`relative flex items-center justify-center overflow-hidden bg-surface-inset ${
            isPortrait ? "h-full aspect-[9/16]" : "size-full"
          }`}
        >
          {project.thumbnail_url ? (
            <MediaImage
              fileUrl={project.thumbnail_url}
              alt=""
              sizes="(min-width: 1280px) 400px, (min-width: 640px) 50vw, 100vw"
              className="size-full object-cover transition-transform duration-500 group-hover:scale-[1.03] motion-reduce:transition-none"
            />
          ) : (
            <span className="flex flex-col items-center gap-2 text-media-foreground/45">
              <Icon name={STAGE_ICONS[project.stage]} className="size-8" />
            </span>
          )}
        </div>
        {selection && (
          <CardCheckbox
            label={messages.deletion.select(project.title)}
            isChecked={selection.isChecked}
            onToggle={selection.onToggle}
          />
        )}
        <span className="timecode absolute bottom-2.5 left-3 rounded-[4px] bg-media/75 px-2 py-0.5 text-[0.6875rem] text-media-foreground/85">
          {messages.projectList.sceneCount(project.scene_count)} · {project.aspect_ratio}
        </span>
        {project.review_count > 0 && (
          <span className="absolute top-2.5 right-3 inline-flex items-center gap-2 rounded-pill bg-accent px-2 py-0.5 text-[0.6875rem] font-semibold text-accent-contrast-foreground">
            <span aria-hidden="true" className="size-1.5 rounded-pill bg-current" />
            {messages.projectList.reviewCount(project.review_count)}
          </span>
        )}
      </MediaFrame>

      <div className="flex flex-1 flex-col gap-3 p-4">
        <StageTrack stage={project.stage} />
        <div className="flex items-start gap-2">
          <h3 className="min-w-0 flex-1 font-semibold leading-snug break-words">
            <Link
              href={href}
              className={`rounded-control after:absolute after:inset-0 after:rounded-card ${FOCUS_RING}`}
            >
              {project.title}
            </Link>
          </h3>
          <StageBadge stage={project.stage} />
        </div>
        <p className="line-clamp-2 text-sm text-muted-strong">{project.topic}</p>
        <div className="mt-auto flex items-center justify-between gap-2 pt-1">
          <div className="flex items-center gap-2 text-xs text-muted">
            {project.format === "cartoon" && (
              <Badge tone="neutral">{messages.projectList.cartoon}</Badge>
            )}
            {isCompleted && (
              <span className="inline-flex items-center gap-1 font-medium text-success-strong">
                <Icon name="play" className="size-3" />
                {messages.projectList.watchVideo}
              </span>
            )}
          </div>
          <div className="relative z-10 flex items-center gap-1">
            {project.format === "narration" && (
              <Link
                href={routes.newProjectFrom(project.id)}
                aria-label={messages.projectList.sameSettingsLabel(project.title)}
                title={messages.projectList.sameSettingsLabel(project.title)}
                className={`${buttonClasses("ghost", "sm")} opacity-80 group-hover:opacity-100`}
              >
                <Icon name="plus" className="size-3.5" />
                {messages.projectList.sameSettings}
              </Link>
            )}
            <Button
              size="sm"
              variant="ghost"
              className="opacity-80 group-hover:opacity-100"
              aria-label={messages.projectList.deleteLabel(project.title)}
              onClick={onDelete}
              isLoading={isDeleting}
            >
              {!isDeleting && <Icon name="close" className="size-3.5" />}
              {messages.common.delete}
            </Button>
          </div>
        </div>
      </div>
    </Card>
  );
}

function EmptyProjects() {
  const messages = useMessages();
  return (
    <EmptyState
      hasZoe
      title={messages.projectList.emptyTitle}
      body={messages.projectList.emptyBody}
      action={
        <Link href={routes.newProject} className={buttonClasses("primary")}>
          <Icon name="plus" />
          {messages.projectList.newProject}
        </Link>
      }
    />
  );
}
