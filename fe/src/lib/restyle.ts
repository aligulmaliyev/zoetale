import type { ProjectRead, SceneRead } from "@/lib/api-client";

const MAX_INSTRUCTION_CHARS = 500;

/** M36: the narration cast members a scene shows that are drawn in the project's style
 * (`project_style`): a style mismatch of the scene's image is theirs to fix. */
export function restyleNames(
  project: Pick<ProjectRead, "library_cast">,
  scene: Pick<SceneRead, "character_ids">,
): string[] {
  return scene.character_ids.flatMap((characterId) => {
    const member = project.library_cast.find((item) => item.id === characterId);
    return member && member.look === "project_style" ? [member.name] : [];
  });
}

/** M36: "Draw {name} in this video's style" as an image edit instruction, as the server
 * writes it for quality mode: at most 500 characters, the style prompt cut first. */
export function restyleInstruction(names: string[], stylePrompt: string): string {
  const head = `Redraw ${names.join(" and ")} in this style: `;
  const tail = "; keep everything else.";
  const room = Math.max(0, MAX_INSTRUCTION_CHARS - head.length - tail.length);
  return head + stylePrompt.trim().slice(0, room) + tail;
}
