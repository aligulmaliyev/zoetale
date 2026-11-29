"use client";

import Link from "next/link";

import { EpisodeMusicPicker } from "@/components/episode-music-picker";
import { MusicGenerateForm, MusicUploadForm } from "@/components/music-add-forms";
import { MusicLibrary } from "@/components/series-music";
import { StageHeader, StageLink, StageLoadError } from "@/components/stage-layout";
import { INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMusicLibrary } from "@/hooks/use-music";
import { useProject } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { EpisodeMusicRead, MusicOwner, ProjectRead } from "@/lib/api-client";
import { TRACK_FIELDS, MUSIC_ROLES } from "@/lib/music";
import { routes } from "@/lib/routes";

/**
 * A narration project's music on its Render page: what plays (none or its own picks). M36:
 * uploading and generating tracks live on the project's Music page, one link away.
 */
export function ProjectMusic({
  project,
  music,
  isDisabled,
}: {
  project: ProjectRead;
  music: EpisodeMusicRead;
  isDisabled: boolean;
}) {
  const messages = useMessages();
  return (
    <div className="flex flex-col gap-2">
      <EpisodeMusicPicker project={project} music={music} isDisabled={isDisabled} />
      <Link
        href={routes.project(project.id).music}
        className={`${INLINE_LINK_CLASSES} inline-flex items-center gap-1 self-start text-xs`}
      >
        <Icon name="music" className="size-3.5" />
        {messages.music.manageProjectMusic}
      </Link>
    </div>
  );
}

/** M36: a project's Music page (`routes.project(id).music`): a narration project's own music library, uploads, and
 * generated instrumentals (the picks stay on the Render page). */
export function ProjectMusicPage({ projectId }: { projectId: string }) {
  const messages = useMessages();
  const { data: project, isPending, error, refetch } = useProject(projectId);
  if (isPending) {
    return <div aria-hidden="true" className="h-96 animate-pulse rounded-card bg-surface-subtle" />;
  }
  if (error) {
    return <StageLoadError error={error} onRetry={() => void refetch()} />;
  }
  return (
    <div className="flex flex-col gap-6">
      <StageHeader
        title={messages.music.projectLibraryTitle}
        intro={messages.music.projectLibraryIntro}
        actions={<StageLink projectId={projectId} stage="render" />}
      />
      {project.format === "cartoon" || project.music === null ? (
        <p className="text-sm text-muted-strong">{messages.music.episodeUsesSeries}</p>
      ) : (
        <ProjectMusicLibrary project={project} music={project.music} />
      )}
    </div>
  );
}

function ProjectMusicLibrary({
  project,
  music,
}: {
  project: ProjectRead;
  music: EpisodeMusicRead;
}) {
  const owner: MusicOwner = { kind: "project", id: project.id };
  const library = useMusicLibrary(owner);
  const picked = new Set(
    MUSIC_ROLES.map((role) => music[TRACK_FIELDS[role]]).filter((id): id is string => !!id),
  );
  if (!library.data) {
    return library.error ? (
      <StageLoadError error={library.error} onRetry={() => void library.refetch()} />
    ) : null;
  }
  return (
    <section className="flex flex-col gap-6">
      <MusicLibrary library={library.data} isPicked={(track) => picked.has(track.id)} />
      <div className="grid gap-6 lg:grid-cols-2">
        <MusicUploadForm owner={owner} library={library.data} />
        <MusicGenerateForm owner={owner} library={library.data} />
      </div>
    </section>
  );
}
