import type { PendingKind, ProjectRead, SceneRead } from "@/lib/api-client";

const PENDING = "pending_approval";

/** How many items of one kind wait for the user's review in a project. */
export function countPending(project: ProjectRead, kind: PendingKind): number {
  return project.scenes.reduce((sum, scene) => sum + pendingInScene(project, scene, kind), 0);
}

function pendingInScene(project: ProjectRead, scene: SceneRead, kind: PendingKind): number {
  if (kind === "images") {
    return scene.current_image?.status === PENDING ? 1 : 0;
  }
  if (kind === "clips") {
    return scene.current_clip?.status === PENDING ? 1 : 0;
  }
  if (project.format === "cartoon") {
    return scene.lines.filter((line) => line.current_audio?.status === PENDING).length;
  }
  return scene.current_audio?.status === PENDING ? 1 : 0;
}

/** The project as it will look once every waiting item of `kind` is approved (optimistic). */
export function withPendingApproved(project: ProjectRead, kind: PendingKind): ProjectRead {
  return {
    ...project,
    scenes: project.scenes.map((scene) => {
      if (kind === "images" && scene.current_image?.status === PENDING) {
        return { ...scene, current_image: { ...scene.current_image, status: "approved" } };
      }
      if (kind === "clips" && scene.current_clip?.status === PENDING) {
        return { ...scene, current_clip: { ...scene.current_clip, status: "approved" } };
      }
      if (kind === "audio" && project.format === "cartoon") {
        return {
          ...scene,
          lines: scene.lines.map((line) =>
            line.current_audio?.status === PENDING
              ? { ...line, current_audio: { ...line.current_audio, status: "approved" } }
              : line,
          ),
        };
      }
      if (kind === "audio" && scene.current_audio?.status === PENDING) {
        return { ...scene, current_audio: { ...scene.current_audio, status: "approved" } };
      }
      return scene;
    }),
  };
}

/** Everything that waits for the user in a project (as the API's `review_count`): scene
 * scripts, current images, audio or line audio, clips, and the render. */
export function projectReviewCount(project: ProjectRead): number {
  const scripts = project.scenes.filter((scene) => scene.script_status === PENDING).length;
  const render = project.current_render?.status === PENDING ? 1 : 0;
  return (
    scripts +
    countPending(project, "images") +
    countPending(project, "audio") +
    countPending(project, "clips") +
    render
  );
}
