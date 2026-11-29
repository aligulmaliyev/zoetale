"use client";

import type { ReactNode } from "react";

import { GenerationActivity } from "@/components/generation-activity";
import { ProjectTimeline } from "@/components/project-timeline";
import type { JobRead, ProjectRead } from "@/lib/api-client";

/**
 * A stage's card page. On wide screens the shell lays stage pages out edge to edge (for the
 * workspace); when a stage cannot use its workspace yet (not reached, no scenes) its cards get
 * back the margins, what is generating, and the film strip that the other pages show.
 */
export function CardPage({
  isWide,
  project,
  activeJobs,
  children,
}: {
  isWide: boolean;
  project: ProjectRead;
  activeJobs: JobRead[];
  children: ReactNode;
}) {
  if (!isWide) {
    return children;
  }
  return (
    <div className="mx-auto flex w-full max-w-[1400px] flex-col gap-5 px-4 py-5 sm:px-6 lg:px-8">
      <GenerationActivity jobs={activeJobs} />
      <ProjectTimeline project={project} />
      <div className="flex flex-col">{children}</div>
    </div>
  );
}
