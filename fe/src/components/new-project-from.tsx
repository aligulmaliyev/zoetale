"use client";

import { NewProjectForm } from "@/components/new-project-form";
import { Alert } from "@/components/ui/alert";
import { useProject } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";

/** The new-project form, started from another narration project's settings when asked. */
export function NewProjectFrom({ fromId }: { fromId: string | null }) {
  const messages = useMessages();
  const template = useProject(fromId ?? "", { enabled: fromId !== null });

  if (fromId === null || template.isError) {
    return <NewProjectForm />;
  }
  if (!template.data) {
    return <div aria-hidden="true" className="h-96 animate-pulse rounded-card bg-surface-subtle" />;
  }
  if (template.data.format !== "narration") {
    return <NewProjectForm />;
  }
  return (
    <div className="flex flex-col gap-6">
      <Alert tone="info">{messages.newProject.fromTemplate(template.data.title)}</Alert>
      <NewProjectForm key={template.data.id} template={template.data} />
    </div>
  );
}
