import type { Metadata } from "next";

import { ProjectPage } from "@/components/pages/project-page";
import { getServerMessages } from "@/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getServerMessages()).nav.jobs };
}

export default async function Project({ params }: PageProps<"/projects/[projectId]">) {
  const { projectId } = await params;
  return <ProjectPage projectId={projectId} />;
}
