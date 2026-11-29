import { redirect } from "next/navigation";
import { routes } from "@/lib/routes";

export default async function ProjectPage(props: PageProps<"/app/projects/[projectId]">) {
  const { projectId } = await props.params;
  redirect(routes.project(projectId).script);
}
