import { ProjectMusicPage } from "@/components/project-music";

export default async function MusicPage(props: PageProps<"/app/projects/[projectId]/music">) {
  const { projectId } = await props.params;
  return <ProjectMusicPage projectId={projectId} />;
}
