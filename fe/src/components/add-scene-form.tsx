"use client";

import { useId, useState, type FormEvent } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { SceneCreate } from "@/lib/api-client";

interface AddSceneFormProps {
  isAdding: boolean;
  isDisabled: boolean;
  error: unknown;
  onAdd: (body: SceneCreate) => Promise<unknown>;
  /** Episode scenes have no narration: their dialogue lines are added after creating them. */
  isEpisode?: boolean;
}

export function AddSceneForm({
  isAdding,
  isDisabled,
  error,
  onAdd,
  isEpisode = false,
}: AddSceneFormProps) {
  const messages = useMessages();
  const narrationId = useId();
  const imagePromptId = useId();
  const [isOpen, setIsOpen] = useState(false);
  const [narration, setNarration] = useState("");
  const [imagePrompt, setImagePrompt] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  function close() {
    setIsOpen(false);
    setNarration("");
    setImagePrompt("");
    setValidationError(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isEpisode && narration.trim() === "") {
      setValidationError(messages.scene.emptyField(messages.scene.narration));
      return;
    }
    if (imagePrompt.trim() === "") {
      setValidationError(messages.scene.emptyField(messages.scene.imagePrompt));
      return;
    }
    setValidationError(null);
    try {
      await onAdd(
        isEpisode ? { image_prompt: imagePrompt } : { narration, image_prompt: imagePrompt },
      );
      close();
    } catch {
      // The parent shows the API error.
    }
  }

  if (!isOpen) {
    return (
      <Button onClick={() => setIsOpen(true)} disabled={isDisabled} className="self-start">
        <span aria-hidden="true">+</span>
        {messages.scene.add}
      </Button>
    );
  }

  return (
    <section className="border-y border-border py-5">
      <form onSubmit={handleSubmit} className="flex flex-col gap-4" noValidate>
        <h3 className="text-base font-semibold">{messages.scene.addTitle}</h3>
        {isEpisode ? (
          <p className="text-sm text-muted-strong">{messages.episodeScript.addSceneHint}</p>
        ) : (
          <div className="flex flex-col gap-2">
            <label htmlFor={narrationId} className="text-sm font-medium">
              {messages.scene.narration}
            </label>
            <textarea
              id={narrationId}
              value={narration}
              onChange={(event) => setNarration(event.target.value)}
              rows={3}
              className={`${TEXTAREA_CLASSES} min-h-20`}
            />
          </div>
        )}
        <div className="flex flex-col gap-2">
          <label htmlFor={imagePromptId} className="text-sm font-medium">
            {messages.scene.imagePrompt}
          </label>
          <textarea
            id={imagePromptId}
            value={imagePrompt}
            onChange={(event) => setImagePrompt(event.target.value)}
            rows={2}
            className={`${TEXTAREA_CLASSES} min-h-16`}
          />
        </div>
        {validationError && (
          <p role="alert" className="text-sm text-danger-strong">
            {validationError}
          </p>
        )}
        {error !== null && error !== undefined && <ErrorAlert error={error} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={isAdding}>
            {messages.common.cancel}
          </Button>
          <Button type="submit" variant="primary" isLoading={isAdding} disabled={isDisabled}>
            {isAdding ? messages.scene.adding : messages.scene.add}
          </Button>
        </div>
      </form>
    </section>
  );
}
