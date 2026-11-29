"use client";

import { useId } from "react";

import { INPUT_CLASSES } from "@/components/ui/field";
import { FOCUS_RING } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { RegenerateReasonBody, RegenerateReasonCode } from "@/lib/api-client";

/** M33: the reasons offered for each thing regenerated (the server accepts only these). */
export const REGENERATE_REASONS = {
  image: ["hands", "face", "other"],
  speech: ["voice", "pronunciation", "other"],
  clip: ["hands", "face", "wrong_motion", "other"],
} as const satisfies Record<string, readonly RegenerateReasonCode[]>;

export type RegenerateKind = keyof typeof REGENERATE_REASONS;

/** The note a reason carries at most (the server's limit). */
const MAX_NOTE_LENGTH = 200;
// The shared input, at the small control height.
const NOTE_CLASSES = INPUT_CLASSES.replace("h-10", "h-control-sm").replace("text-sm", "text-xs");

/**
 * M33: "Why regenerate?" Optional chips (and a short note) sent with the next regeneration.
 * An image's or a clip's reason is added to its prompt as a correction; speech keeps it for
 * the statistics only.
 */
export function RegenerateReasonField({
  kind,
  value,
  onChange,
  isDisabled = false,
}: {
  kind: RegenerateKind;
  value: RegenerateReasonBody | null;
  onChange: (value: RegenerateReasonBody | null) => void;
  isDisabled?: boolean;
}) {
  const messages = useMessages();
  const text = messages.regenerateReason;
  const noteId = useId();
  return (
    <details className="text-xs" open={value !== null || undefined}>
      <summary className={`cursor-pointer rounded-control text-muted-strong ${FOCUS_RING}`}>
        {value ? text.chosen(text.codes[value.code]) : text.summary}
      </summary>
      <fieldset disabled={isDisabled} className="mt-2 flex flex-col gap-2">
        <legend className="sr-only">{text.legend}</legend>
        <div className="flex flex-wrap gap-2">
          {REGENERATE_REASONS[kind].map((code) => {
            const isChosen = value?.code === code;
            return (
              <button
                key={code}
                type="button"
                aria-pressed={isChosen}
                onClick={() => onChange(isChosen ? null : { code, note: value?.note ?? "" })}
                className={`min-h-control-sm rounded-pill border px-3 text-xs ${FOCUS_RING} ${
                  isChosen
                    ? "border-foreground/60 bg-surface-subtle text-foreground"
                    : "border-border text-muted-strong hover:border-border-strong"
                }`}
              >
                {text.codes[code]}
              </button>
            );
          })}
        </div>
        {value && (
          <>
            <label htmlFor={noteId} className="sr-only">
              {text.note}
            </label>
            <input
              id={noteId}
              type="text"
              value={value.note}
              maxLength={MAX_NOTE_LENGTH}
              placeholder={text.notePlaceholder}
              onChange={(event) => onChange({ ...value, note: event.target.value })}
              className={NOTE_CLASSES}
            />
            <p className="text-muted">{kind === "speech" ? text.speechHint : text.promptHint}</p>
          </>
        )}
      </fieldset>
    </details>
  );
}
