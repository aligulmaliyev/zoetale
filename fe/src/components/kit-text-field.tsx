"use client";

import { useId } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { Spinner } from "@/components/ui/spinner";
import { useUpdateKitText } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectRead } from "@/lib/api-client";

/** Release 1.9: "Allow numbers and names on clothing" (a narration project's images). */
export function KitTextField({
  checked,
  isDisabled,
  isSaving = false,
  onChange,
}: {
  checked: boolean;
  isDisabled: boolean;
  isSaving?: boolean;
  onChange: (checked: boolean) => void;
}) {
  const messages = useMessages();
  const checkboxId = useId();
  const hintId = useId();
  return (
    <div className="flex items-start gap-3">
      <input
        id={checkboxId}
        type="checkbox"
        checked={checked}
        disabled={isDisabled || isSaving}
        aria-describedby={hintId}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 size-4 rounded-control border-border accent-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed"
      />
      <div className="min-w-0">
        <label htmlFor={checkboxId} className="text-sm font-medium">
          {messages.kitText.label}
        </label>
        <p id={hintId} className="text-xs text-muted">
          {messages.kitText.hint}
        </p>
      </div>
      {isSaving && <Spinner />}
    </div>
  );
}

/** The same checkbox on a narration project's Storyboard page, saved at once. */
export function ProjectKitTextSetting({
  project,
  isDisabled = false,
}: {
  project: ProjectRead;
  isDisabled?: boolean;
}) {
  const update = useUpdateKitText(project.id);
  if (project.format !== "narration") {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      <KitTextField
        checked={project.allow_kit_text ?? false}
        isDisabled={isDisabled}
        isSaving={update.isPending}
        onChange={(checked) => update.mutate(checked)}
      />
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
    </div>
  );
}
