"use client";

import Link from "next/link";

import { ErrorAlert } from "@/components/ui/alert";
import { INLINE_LINK_CLASSES } from "@/components/ui/button";
import { useCharacterUsage } from "@/hooks/use-library";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectStage } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/** The page of a project's stage (a completed project opens on its render). */
function stagePath(projectId: string, stage: ProjectStage): string {
  return routes.project(projectId).page(stage === "completed" ? "render" : stage);
}

/** M34: where a library character is used: its series copies and the projects casting it. */
export function CharacterUsageList({ characterId }: { characterId: string }) {
  const messages = useMessages();
  const text = messages.library.usage;
  const usage = useCharacterUsage(characterId);

  let content;
  if (usage.isPending) {
    content = <p className="text-xs text-muted">{text.loading}</p>;
  } else if (usage.error) {
    content = <ErrorAlert error={usage.error} />;
  } else if (usage.data.series_copies.length === 0 && usage.data.narration_projects.length === 0) {
    content = <p className="text-xs text-muted">{text.none}</p>;
  } else {
    content = (
      <>
        {usage.data.series_copies.length > 0 && (
          <div className="flex flex-col gap-1">
            <h4 className="text-xs font-semibold text-muted-strong">{text.seriesCopies}</h4>
            <ul className="flex flex-col gap-1">
              {usage.data.series_copies.map((copy) => (
                <li key={copy.character_id} className="flex flex-wrap items-baseline gap-x-2">
                  <Link
                    href={routes.series(copy.series_id).character(copy.character_id)}
                    className={`text-sm ${INLINE_LINK_CLASSES}`}
                  >
                    {copy.name}
                  </Link>
                  <span className="text-xs text-muted">{text.copyIn(copy.series_title)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {usage.data.narration_projects.length > 0 && (
          <div className="flex flex-col gap-1">
            <h4 className="text-xs font-semibold text-muted-strong">{text.projects}</h4>
            <ul className="flex flex-col gap-1">
              {usage.data.narration_projects.map((project) => (
                <li key={project.project_id} className="flex flex-wrap items-baseline gap-x-2">
                  <Link
                    href={stagePath(project.project_id, project.stage)}
                    className={`text-sm ${INLINE_LINK_CLASSES}`}
                  >
                    {project.title}
                  </Link>
                  <span className="text-xs text-muted">
                    {text.stage(messages.stage[project.stage])}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </>
    );
  }

  return (
    <section className="flex flex-col gap-3" aria-labelledby={`usage-${characterId}`}>
      <div>
        <h3 id={`usage-${characterId}`} className="text-sm font-semibold">
          {text.title}
        </h3>
        <p className="text-xs text-muted">{text.intro}</p>
      </div>
      {content}
    </section>
  );
}
