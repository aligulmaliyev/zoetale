"use client";

import { useId } from "react";

import { useMessages } from "@/i18n/locale-provider";
import type { SpeechPace } from "@/lib/api-client";

export const SPEECH_PACES: SpeechPace[] = ["slow", "normal", "fast"];

interface SpeechPaceChoiceProps {
  value: SpeechPace;
  onChange: (pace: SpeechPace) => void;
  isDisabled?: boolean;
  /** Shown under the choices; the default says a change sends audio to draft. */
  hint?: string;
}

/** M37: how fast a voice speaks (slower / normal / faster), the same for both providers. */
export function SpeechPaceChoice({
  value,
  onChange,
  isDisabled = false,
  hint,
}: SpeechPaceChoiceProps) {
  const messages = useMessages();
  const groupName = useId();
  const hintId = useId();
  const text = messages.speechPace;
  return (
    <fieldset className="flex flex-col gap-2" aria-describedby={hintId}>
      <legend className="mb-2 text-sm font-medium">{text.label}</legend>
      <div className="flex flex-wrap gap-2">
        {SPEECH_PACES.map((pace) => (
          <label
            key={pace}
            className={`flex items-center gap-2 rounded-control border px-3 py-1.5 text-sm has-focus-visible:outline-2 has-focus-visible:outline-focus ${
              pace === value ? "border-border-strong bg-surface shadow-low" : "border-border"
            } ${isDisabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}
          >
            <input
              type="radio"
              name={groupName}
              value={pace}
              checked={pace === value}
              disabled={isDisabled}
              onChange={() => onChange(pace)}
              className="size-4 shrink-0 accent-foreground"
            />
            {text.options[pace]}
          </label>
        ))}
      </div>
      <p id={hintId} className="text-xs text-muted">
        {hint ?? text.hint}
      </p>
    </fieldset>
  );
}
