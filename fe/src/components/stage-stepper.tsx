"use client";

import { GuardedLink } from "@/components/unsaved-changes";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { canMakeAudio } from "@/lib/stage-gates";
import type { ProjectRead, ProjectStage } from "@/lib/api-client";
import { routes } from "@/lib/routes";

export type PipelineStage = Exclude<ProjectStage, "completed">;

export const PIPELINE_STAGES: PipelineStage[] = [
  "script",
  "storyboard",
  "voiceover",
  "animation",
  "render",
];

/** `open`: a later stage whose work may already start (the voiceover beside the storyboard). */
type StepState = "done" | "current" | "open" | "locked";

function stepState(stage: PipelineStage, projectStage: ProjectStage): StepState {
  if (projectStage === "completed") {
    return "done";
  }
  if (stage === "voiceover" && canMakeAudio(projectStage) && projectStage === "storyboard") {
    return "open";
  }
  const stageIndex = PIPELINE_STAGES.indexOf(stage);
  const projectIndex = PIPELINE_STAGES.indexOf(projectStage);
  if (stageIndex < projectIndex) {
    return "done";
  }
  return stageIndex === projectIndex ? "current" : "locked";
}

/** Whether a stage of the project can be opened (it is not locked yet). */
export function isStageOpen(stage: PipelineStage, projectStage: ProjectStage): boolean {
  return stepState(stage, projectStage) !== "locked";
}

const BAR_CLASSES: Record<StepState, string> = {
  done: "bg-success",
  current: "bg-accent",
  open: "bg-info",
  locked: "bg-border-strong",
};

/** How much of each stage is approved: scripts, images, audio (episode: line audio), clips. */
export type StageCounts = Partial<Record<PipelineStage, { approved: number; total: number }>>;

export function stageCounts(project: ProjectRead): StageCounts {
  const scenes = project.scenes;
  const count = (items: readonly { status: string }[]) => ({
    approved: items.filter((item) => item.status === "approved").length,
    total: items.length,
  });
  const lines = scenes.flatMap((scene) => scene.lines);
  return {
    script: count(scenes.map((scene) => ({ status: scene.script_status }))),
    storyboard: count(scenes.map((scene) => ({ status: scene.current_image?.status ?? "" }))),
    voiceover:
      project.format === "cartoon"
        ? count(lines.map((line) => ({ status: line.current_audio?.status ?? "" })))
        : count(scenes.map((scene) => ({ status: scene.current_audio?.status ?? "" }))),
    animation: count(scenes.map((scene) => ({ status: scene.current_clip?.status ?? "" }))),
  };
}

interface StageStepperProps {
  projectId: string;
  projectStage: ProjectStage;
  activeStage: PipelineStage | null;
  /** "3/4" after a stage's name, when known. */
  counts?: StageCounts;
}

/**
 * The project's five stages as one compact bar: a green dot where approved, amber where the
 * project waits for you, a lock ahead. The page being viewed is raised.
 */
export function StageStepper({ projectId, projectStage, activeStage, counts }: StageStepperProps) {
  const messages = useMessages();
  return (
    <nav aria-label={messages.project.stepperLabel} className="relative min-w-0 overflow-x-auto">
      <ol className="flex items-center gap-0.5">
        {PIPELINE_STAGES.map((stage) => {
          const state = stepState(stage, projectStage);
          const isActive = stage === activeStage;
          const count = counts?.[stage];
          const content = (
            <>
              <span
                aria-hidden="true"
                className={`size-1.5 shrink-0 rounded-pill ${BAR_CLASSES[state]}`}
              />
              <span className="truncate font-medium">{messages.stage[stage]}</span>
              {count && count.total > 0 && (
                <span className="timecode text-2xs text-faint">
                  {count.approved}/{count.total}
                </span>
              )}
              {state === "locked" && <Icon name="lock" className="size-3 text-faint" />}
            </>
          );
          const base =
            "flex h-control items-center gap-2 rounded-control px-3 text-xs whitespace-nowrap";
          return (
            <li key={stage} className="flex items-center">
              {state !== "locked" ? (
                <GuardedLink
                  href={routes.project(projectId).page(stage)}
                  aria-current={isActive ? "step" : undefined}
                  className={`${base} ${FOCUS_RING} ${
                    isActive
                      ? state === "current"
                        ? "bg-accent-surface text-accent-foreground"
                        : "bg-surface-pressed text-foreground"
                      : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
                  }`}
                >
                  {content}
                </GuardedLink>
              ) : (
                <span
                  title={messages.project.stageLocked}
                  aria-disabled="true"
                  aria-current={isActive ? "step" : undefined}
                  className={`${base} cursor-not-allowed text-muted`}
                >
                  {content}
                  <span className="sr-only">({messages.project.stageLocked})</span>
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
