"use client";

import { useId, useState } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import type { PronunciationEntry, TtsProviderName } from "@/lib/api-client";
import {
  MAX_PRONUNCIATIONS,
  MAX_SAY_LENGTH,
  MAX_WORD_LENGTH,
  cleanPronunciations,
  isSamePronunciations,
  pronunciationProblem,
  type PronunciationProblem,
} from "@/lib/pronunciations";

const INPUT_CLASSES =
  "min-h-control-lg w-full min-w-0 rounded-control border border-border-strong bg-surface-inset px-3 text-sm focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-focus disabled:opacity-60";

function problemText(problem: PronunciationProblem, messages: Messages): string {
  const text = messages.pronunciations.problem;
  switch (problem.kind) {
    case "empty":
      return text.empty(problem.index + 1);
    case "tooLong":
      return text.tooLong(problem.index + 1);
    case "duplicate":
      return text.duplicate(problem.word);
    case "tooMany":
      return text.tooMany;
  }
}

/**
 * M36: the words a narrator (or a series' voices) says differently: rows of a word and how to
 * say it, edited here and saved as one list. Saving a changed word sends the speech that says
 * it back to draft (the page lists what changed).
 */
export function PronunciationEditor({
  entries,
  isSaving,
  error,
  onSave,
  provider,
}: {
  entries: readonly PronunciationEntry[];
  isSaving: boolean;
  error: unknown;
  onSave: (entries: PronunciationEntry[]) => void;
  /** M37: Gemini projects get a note about names with a hard K or G. */
  provider?: TtsProviderName;
}) {
  const messages = useMessages();
  const text = messages.pronunciations;
  const headingId = useId();
  // The draft follows the saved list until the user edits it.
  const [draft, setDraft] = useState<PronunciationEntry[] | null>(null);
  const rows = draft ?? [...entries];
  const isChanged = draft !== null && !isSamePronunciations(draft, entries);
  const problem = draft === null ? null : pronunciationProblem(draft);

  function update(index: number, field: keyof PronunciationEntry, value: string) {
    setDraft(rows.map((row, rowIndex) => (rowIndex === index ? { ...row, [field]: value } : row)));
  }

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <div>
        <h3 id={headingId} className="text-sm font-semibold">
          {text.title}
        </h3>
        <p className="mt-1 text-xs text-muted-strong">{text.intro}</p>
        {provider === "gemini" && <p className="mt-1 text-xs text-muted">{text.hardSoundNote}</p>}
      </div>
      {rows.length === 0 ? (
        <p className="text-xs text-muted">{text.empty}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          <li
            aria-hidden="true"
            className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] gap-2 text-xs text-muted"
          >
            <span>{text.word}</span>
            <span>{text.say}</span>
            <span className="w-8" />
          </li>
          {rows.map((row, index) => (
            <li
              key={index}
              className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-2"
            >
              <input
                value={row.word}
                maxLength={MAX_WORD_LENGTH}
                aria-label={text.wordLabel(index + 1)}
                onChange={(event) => update(index, "word", event.target.value)}
                disabled={isSaving}
                className={INPUT_CLASSES}
              />
              <input
                value={row.say}
                maxLength={MAX_SAY_LENGTH}
                aria-label={text.sayLabel(index + 1)}
                onChange={(event) => update(index, "say", event.target.value)}
                disabled={isSaving}
                className={INPUT_CLASSES}
              />
              <Button
                size="sm"
                variant="ghost"
                aria-label={text.remove(row.word.trim())}
                title={text.remove(row.word.trim())}
                onClick={() => setDraft(rows.filter((_, rowIndex) => rowIndex !== index))}
                disabled={isSaving}
              >
                <Icon name="close" className="size-3.5" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {problem !== null && rows.length > 0 && (
        <p role="status" className="text-xs text-accent-strong">
          {problemText(problem, messages)}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          onClick={() => setDraft([...rows, { word: "", say: "" }])}
          disabled={isSaving || rows.length >= MAX_PRONUNCIATIONS}
        >
          <Icon name="plus" className="size-3.5" />
          {text.add}
        </Button>
        <span className="timecode text-xs text-muted">
          {text.count(rows.length, MAX_PRONUNCIATIONS)}
        </span>
        {isChanged && (
          <>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto"
              onClick={() => setDraft(null)}
              disabled={isSaving}
            >
              {messages.common.discard}
            </Button>
            <Button
              size="sm"
              variant="primary"
              isLoading={isSaving}
              disabled={problem !== null}
              onClick={() => onSave(cleanPronunciations(rows))}
            >
              {isSaving ? messages.common.saving : text.save}
            </Button>
          </>
        )}
      </div>
      {isChanged && <p className="text-xs text-muted">{text.changedHint}</p>}
      {error !== null && error !== undefined && <ErrorAlert error={error} />}
    </section>
  );
}
