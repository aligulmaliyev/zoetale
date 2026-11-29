import { BackLink } from "@/components/back-link";
import { NewProjectFrom } from "@/components/new-project-from";
import { PageHeader, pageClasses } from "@/components/page-header";
import { getServerMessages } from "@/i18n/server";
import { routes } from "@/lib/routes";

export default async function NewProjectPage({ searchParams }: PageProps<"/app/projects/new">) {
  const messages = await getServerMessages();
  const { from } = await searchParams;
  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <BackLink href={routes.projects} label={messages.newProject.back} />
      <PageHeader title={messages.newProject.title} />
      <NewProjectFrom fromId={typeof from === "string" ? from : null} />
    </main>
  );
}
