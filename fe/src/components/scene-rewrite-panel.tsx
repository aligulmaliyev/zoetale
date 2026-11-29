"use client";

import { useId, useState } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useRewriteScene } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, SceneRead, SceneRewrite } from "@/lib/api-client";

interface SceneRewritePanelProps {
  scene: SceneRead;
  /** Episode scenes: the cast, to name each line's speaker. Absent for narration. */
  cast?: CharacterRead[];
  isDisabled: boolean;
  /** Put the suggestion into the scene (narration: the editor; episode: the lines). */
  onApply: (rewrite: SceneRewrite) => Promise<void> | void;
}

const PRESETS = ["shorter", "dramatic", "simpler", "funnier"] as const;

/**
 * "Rewrite with AI": a preset or a free instruction asks the text model for a rewrite of the
 * scene; the suggestion is shown beside the current text and changes nothing until used.
 */
export function SceneRewritePanel({ scene, cast, isDisabled, onApply }: SceneRewritePanelProps) {
  const messages = useMessages();
  const text = messages.rewrite;
  const inputId = useId();
  const rewrite = useRewriteScene();
  const [isOpen, setIsOpen] = useState(false);
  const [instruction, setInstruction] = useState("");
  const [isApplying, setIsApplying] = useState(false);
  const isEpisode = cast !== undefined;
  const suggestion = rewrite.data;
  const speakerName = (characterId: string | null) =>
    characterId === null
      ? text.narrator
      : (cast?.find((character) => character.id === characterId)?.name ?? text.narrator);

  function ask(value: string) {
    const trimmed = value.trim();
    if (trimmed) {
      rewrite.mutate({ sceneId: scene.id, instruction: trimmed });
    }
  }

  function close() {
    setIsOpen(false);
    setInstruction("");
    rewrite.reset();
  }

  if (!isOpen) {
    return (
      <Button
        size="sm"
        variant="ghost"
        className="self-start"
        disabled={isDisabled}
        onClick={() => setIsOpen(true)}
      >
        <Icon name="sparkle" />
        {text.open}
      </Button>
    );
  }

  return (
    <section
      aria-label={text.title}
      className="flex flex-col gap-3 rounded-control border border-border bg-surface-subtle p-3"
    >
      <div className="flex flex-wrap gap-2">
        {PRESETS.map((preset) => (
          <Button
            key={preset}
            size="sm"
            variant="secondary"
            disabled={isDisabled || rewrite.isPending}
            onClick={() => {
              setInstruction(text.presets[preset]);
              ask(text.presets[preset]);
            }}
          >
            {text.presets[preset]}
          </Button>
        ))}
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          ask(instruction);
        }}
      >
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <label htmlFor={inputId} className="text-sm font-medium">
            {text.instructionLabel}
          </label>
          <input
            id={inputId}
            value={instruction}
            maxLength={500}
            placeholder={text.placeholder}
            onChange={(event) => setInstruction(event.target.value)}
            className={INPUT_CLASSES}
          />
        </div>
        <Button
          type="submit"
          variant="primary"
          isLoading={rewrite.isPending}
          disabled={isDisabled || instruction.trim() === ""}
        >
          {rewrite.isPending ? text.working : text.submit}
        </Button>
        <Button variant="ghost" onClick={close} disabled={rewrite.isPending}>
          {text.discard}
        </Button>
      </form>

      {rewrite.error && <ErrorAlert error={rewrite.error} onDismiss={() => rewrite.reset()} />}

      {suggestion && (
        <div className="flex flex-col gap-3 border-t border-border pt-3">
          {isEpisode ? (
            <ol className="flex flex-col gap-2">
              {scene.lines.map((line, index) => (
                <li key={line.id} className="grid gap-1 text-sm sm:grid-cols-2 sm:gap-3">
                  <p className="text-muted-strong">
                    <span className="font-medium text-foreground">
                      {speakerName(line.character_id)}:
                    </span>{" "}
                    {line.text}
                  </p>
                  <p className="text-foreground">
                    <Icon name="arrowRight" className="mr-2 inline size-3.5 text-accent" />
                    {suggestion.lines[index]}
                  </p>
                </li>
              ))}
            </ol>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <p className="slate text-muted">{text.current}</p>
                <p className="mt-1 text-sm text-muted-strong">{scene.narration}</p>
              </div>
              <div>
                <p className="slate text-accent-strong">{text.suggested}</p>
                <p className="mt-1 text-sm">{suggestion.narration}</p>
              </div>
            </div>
          )}
          {suggestion.image_prompt.trim() !== scene.image_prompt.trim() && (
            <p className="text-xs text-muted">{text.imagePromptChanged}</p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted">{text.applyHint}</p>
            <Button
              size="sm"
              variant="primary"
              isLoading={isApplying}
              disabled={isDisabled}
              onClick={() => {
                setIsApplying(true);
                Promise.resolve(onApply(suggestion))
                  .then(close)
                  .catch(() => undefined)
                  .finally(() => setIsApplying(false));
              }}
            >
              <Icon name="check" />
              {isEpisode ? text.applyLines : text.apply}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
