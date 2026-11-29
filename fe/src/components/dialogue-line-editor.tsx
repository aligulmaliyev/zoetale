"use client";

import { useEffect, useId, useState, type ReactNode } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead, DialogueLineRead, LineUpdate } from "@/lib/api-client";
import { speakerOf } from "@/lib/dialogue";
import { AUDIO_TAGS, MAX_AUDIO_TAGS, toggleAudioTag } from "@/lib/tts-providers";

const NARRATOR_VALUE = "";

const SELECT_CLASSES =
  "h-9 w-full min-w-0 rounded-control border border-border bg-surface px-2 text-sm font-medium text-foreground shadow-low focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed disabled:opacity-60";

const STYLE_INPUT_CLASSES =
  "h-8 w-full min-w-0 rounded-control border border-transparent bg-transparent px-2 text-xs text-muted-strong italic placeholder:text-muted hover:border-border focus-visible:border-focus focus-visible:bg-surface focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed";

interface DialogueLineEditorProps {
  line: DialogueLineRead;
  lineNumber: number;
  cast: CharacterRead[];
  isDisabled: boolean;
  canMoveUp: boolean;
  canMoveDown: boolean;
  onSave: (changes: LineUpdate) => Promise<unknown>;
  onMove: (position: number) => void;
  onDelete: () => void;
  onDirtyChange: (lineId: string, isDirty: boolean) => void;
  /** M28: the series speaks with ElevenLabs, which hears delivery tags. */
  hasAudioTags?: boolean;
}

/**
 * One dialogue line: speaker, text, and emotion. The speaker saves at once; text and emotion
 * save when the field loses focus. Unsaved text stays local until the server has it.
 */
export function DialogueLineEditor({
  line,
  lineNumber,
  cast,
  isDisabled,
  canMoveUp,
  canMoveDown,
  onSave,
  onMove,
  onDelete,
  onDirtyChange,
  hasAudioTags = false,
}: DialogueLineEditorProps) {
  const messages = useMessages();
  const textId = useId();
  const [text, setText] = useState<string | null>(null);
  const [style, setStyle] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const speaker = speakerOf(line, cast);

  const textValue = text ?? line.text;
  const styleValue = style ?? line.style;
  const isDirty =
    (text !== null && text.trim() !== line.text) || (style !== null && style.trim() !== line.style);

  useEffect(() => {
    onDirtyChange(line.id, isDirty || isSaving);
  }, [line.id, isDirty, isSaving, onDirtyChange]);
  useEffect(() => () => onDirtyChange(line.id, false), [line.id, onDirtyChange]);

  async function save(changes: LineUpdate) {
    setIsSaving(true);
    setError(null);
    try {
      await onSave(changes);
      return true;
    } catch (saveError) {
      setError(saveError);
      return false;
    } finally {
      setIsSaving(false);
    }
  }

  async function handleBlur() {
    const changes: LineUpdate = {};
    if (text !== null && text.trim() !== line.text) {
      if (text.trim() === "") {
        setError(new Error(messages.line.textRequired));
        return;
      }
      changes.text = text.trim();
    }
    if (style !== null && style.trim() !== line.style) {
      changes.style = style.trim();
    }
    if (Object.keys(changes).length === 0) {
      setText(null);
      setStyle(null);
      return;
    }
    if (await save(changes)) {
      setText(null);
      setStyle(null);
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-control border border-border bg-surface-subtle p-2 sm:p-3">
      <div className="flex items-center gap-2">
        <CharacterAvatar character={speaker} size="sm" />
        <label className="sr-only" htmlFor={`${textId}-speaker`}>
          {messages.line.speaker(lineNumber)}
        </label>
        <select
          id={`${textId}-speaker`}
          value={line.character_id ?? NARRATOR_VALUE}
          disabled={isDisabled || isSaving}
          onChange={(event) =>
            void save({
              character_id: event.target.value === NARRATOR_VALUE ? null : event.target.value,
            })
          }
          className={`${SELECT_CLASSES} max-w-44`}
        >
          <option value={NARRATOR_VALUE}>{messages.character.narrator}</option>
          {cast.map((character) => (
            <option key={character.id} value={character.id}>
              {character.name}
            </option>
          ))}
        </select>
        {isDirty && !isSaving && (
          <span className="text-xs font-medium text-accent-strong">{messages.line.unsaved}</span>
        )}
        {isSaving && (
          <span role="status" className="text-xs text-muted">
            {messages.common.saving}
          </span>
        )}
        <div className="ml-auto flex items-center">
          <LineIconButton
            label={messages.line.moveUp(lineNumber)}
            disabled={isDisabled || !canMoveUp}
            onClick={() => onMove(line.position - 1)}
          >
            <path d="M10 4l-6 6h4v6h4v-6h4z" />
          </LineIconButton>
          <LineIconButton
            label={messages.line.moveDown(lineNumber)}
            disabled={isDisabled || !canMoveDown}
            onClick={() => onMove(line.position + 1)}
          >
            <path d="M10 16l6-6h-4V4H8v6H4z" />
          </LineIconButton>
          <LineIconButton
            label={messages.line.delete(lineNumber)}
            disabled={isDisabled}
            onClick={onDelete}
            isDanger
          >
            <path d="M7 3h6l1 2h3v2H3V5h3l1-2zm-2 6h10l-1 8H6L5 9z" />
          </LineIconButton>
        </div>
      </div>
      <label className="sr-only" htmlFor={textId}>
        {messages.line.text(lineNumber)}
      </label>
      <textarea
        id={textId}
        value={textValue}
        onChange={(event) => setText(event.target.value)}
        onBlur={() => void handleBlur()}
        disabled={isDisabled}
        maxLength={1000}
        rows={1}
        className={`${TEXTAREA_CLASSES} min-h-10`}
      />
      <label className="sr-only" htmlFor={`${textId}-style`}>
        {messages.line.style(lineNumber)}
      </label>
      <input
        id={`${textId}-style`}
        value={styleValue}
        onChange={(event) => setStyle(event.target.value)}
        onBlur={() => void handleBlur()}
        disabled={isDisabled}
        maxLength={200}
        placeholder={messages.line.stylePlaceholder}
        className={STYLE_INPUT_CLASSES}
      />
      {hasAudioTags && (
        <div
          role="group"
          aria-label={messages.line.audioTags(lineNumber)}
          className="flex flex-wrap gap-1 px-1"
        >
          {AUDIO_TAGS.map((tag) => {
            const isChosen = line.audio_tags.includes(tag);
            const isFull = !isChosen && line.audio_tags.length >= MAX_AUDIO_TAGS;
            return (
              <button
                key={tag}
                type="button"
                aria-pressed={isChosen}
                disabled={isDisabled || isSaving || isFull}
                onClick={() => void save({ audio_tags: toggleAudioTag(line.audio_tags, tag) })}
                className={`min-h-7 rounded-pill border px-2 text-xs transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-40 ${
                  isChosen
                    ? "border-border-strong bg-surface font-medium text-foreground shadow-low"
                    : "border-border text-muted-strong hover:bg-surface"
                }`}
              >
                [{messages.line.audioTagNames[tag]}]
              </button>
            );
          })}
        </div>
      )}
      {error !== null && <ErrorAlert error={error} onDismiss={() => setError(null)} />}
    </div>
  );
}

function LineIconButton({
  label,
  disabled,
  onClick,
  isDanger = false,
  children,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
  isDanger?: boolean;
  children: ReactNode;
}) {
  return (
    <Button
      variant="ghost"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className={`size-8 px-0 ${isDanger ? "hover:bg-danger-surface hover:text-danger-strong" : ""}`}
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="size-4">
        {children}
      </svg>
    </Button>
  );
}
