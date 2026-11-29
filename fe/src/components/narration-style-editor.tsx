"use client";

import { useId, useState, type FormEvent } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";

export const MAX_NARRATION_STYLE_LENGTH = 500;

interface NarrationStyleEditorProps {
  narrationStyle: string;
  isSaving: boolean;
  error: unknown;
  onSave: (narrationStyle: string) => void;
}

/** The project's narration style; the saved value always comes from the server. */
export function NarrationStyleEditor({
  narrationStyle,
  isSaving,
  error,
  onSave,
}: NarrationStyleEditorProps) {
  const messages = useMessages();
  const textareaId = useId();
  const hintId = useId();
  const [draft, setDraft] = useState<string | null>(null);

  const value = draft ?? narrationStyle;
  const isTooLong = value.trim().length > MAX_NARRATION_STYLE_LENGTH;
  const isChanged = value.trim() !== narrationStyle;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isChanged && !isTooLong) {
      // The draft stays until the server echoes it back (then it is no longer "changed").
      onSave(value.trim());
    }
  }

  const text = messages.narrationStyle;

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-2">
      <label htmlFor={textareaId} className="text-sm font-medium">
        {text.label}
      </label>
      <textarea
        id={textareaId}
        value={value}
        onChange={(event) => setDraft(event.target.value)}
        disabled={isSaving}
        rows={2}
        aria-describedby={hintId}
        aria-invalid={isTooLong || undefined}
        className={`${TEXTAREA_CLASSES} min-h-16`}
      />
      <div className="flex flex-wrap items-start gap-2">
        <div id={hintId} className="min-w-0 flex-1 text-xs text-muted">
          <p>{text.hint}</p>
          <p>{text.usedHint}</p>
          {isTooLong && (
            <p className="font-medium text-danger-strong">
              {text.tooLong(MAX_NARRATION_STYLE_LENGTH)}
            </p>
          )}
        </div>
        <Button type="submit" isLoading={isSaving} disabled={!isChanged || isTooLong}>
          {isSaving ? text.saving : text.save}
        </Button>
      </div>
      {error !== null && error !== undefined && <ErrorAlert error={error} />}
    </form>
  );
}
