import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader, pageClasses } from "@/components/page-header";
import { ProjectList } from "@/components/project-list";
import { buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { getServerMessages } from "@/i18n/server";
import { routes } from "@/lib/routes";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  return { title: messages.projectList.title };
}

export default async function ProjectsPage() {
  const messages = await getServerMessages();
  return (
    <main id="main" tabIndex={-1} className={pageClasses()}>
      <PageHeader
        eyebrow={messages.nav.workspace}
        title={messages.projectList.title}
        intro={messages.projectList.intro}
        actions={
          <Link href={routes.newProject} className={buttonClasses("primary")}>
            <Icon name="plus" />
            {messages.projectList.newProject}
          </Link>
        }
      />
      <div className="pt-8">
        <ProjectList />
      </div>
    </main>
  );
}
