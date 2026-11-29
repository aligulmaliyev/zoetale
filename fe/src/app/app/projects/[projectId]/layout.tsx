import { ProjectShell } from "@/components/project-shell";

export default async function ProjectLayout(props: LayoutProps<"/app/projects/[projectId]">) {
  const { projectId } = await props.params;
  return <ProjectShell projectId={projectId}>{props.children}</ProjectShell>;
}
