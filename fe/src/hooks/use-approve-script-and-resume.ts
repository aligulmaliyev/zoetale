"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { refreshProject, useAdvanceProject, useApproveScene } from "@/hooks/use-project";
import type { ProjectRead, ProjectStage } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { isStageBefore, isStageComplete } from "@/lib/stage-gates";

interface ApproveScriptAndResumeVariables {
  sceneId: string;
  /** The stage whose page the user is on; the project advances back to it at most. */
  resumeStage: ProjectStage;
}

/**
 * Approves a scene script and, in the same user action, advances the project back towards
 * `resumeStage` while each stage's gate is met. A narration edit moves the project back to
 * the Script stage; this lets a later stage's page (e.g. Voiceover) return to where it was.
 * Resolves with the stage the project ends at.
 */
export function useApproveScriptAndResume(projectId: string) {
  const queryClient = useQueryClient();
  const approveScript = useApproveScene(projectId);
  const advance = useAdvanceProject(projectId);

  return useMutation({
    mutationFn: async ({ sceneId, resumeStage }: ApproveScriptAndResumeVariables) => {
      await approveScript.mutateAsync(sceneId);
      await refreshProject(queryClient, projectId);
      let project = queryClient.getQueryData<ProjectRead>(queryKeys.project(projectId));
      while (
        project &&
        isStageBefore(project.stage, resumeStage) &&
        isStageComplete(project, project.stage)
      ) {
        project = await advance.mutateAsync();
      }
      return project?.stage ?? null;
    },
  });
}
