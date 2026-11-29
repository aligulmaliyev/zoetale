"use client";

import { useId } from "react";

import { useFeature } from "@/hooks/use-platform";
import { useMessages } from "@/i18n/locale-provider";
import type { TtsProviderName } from "@/lib/api-client";
import { providerLabel } from "@/lib/tts-providers";

interface TtsProviderChoiceProps {
  choices: TtsProviderName[];
  value: TtsProviderName;
  onChange: (provider: TtsProviderName) => void;
  isDisabled?: boolean;
}

/** M28: which provider speaks (Gemini or ElevenLabs); shown only when there is a choice. */
export function TtsProviderChoice({
  choices,
  value,
  onChange,
  isDisabled = false,
}: TtsProviderChoiceProps) {
  const messages = useMessages();
  const groupName = useId();
  const hasElevenLabs = useFeature("elevenlabs");
  // M43: ElevenLabs switched off by an admin is not offered (kept while it is the choice).
  const offered = choices.filter(
    (name) => name !== "elevenlabs" || hasElevenLabs || name === value,
  );
  if (offered.length < 2) {
    return null;
  }
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-medium">{messages.ttsProvider.label}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {offered.map((name) => (
          <label
            key={name}
            className={`flex items-start gap-3 rounded-control border px-3 py-2 has-focus-visible:outline-2 has-focus-visible:outline-focus ${
              name === value ? "border-border-strong bg-surface shadow-low" : "border-border"
            } ${isDisabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}
          >
            <input
              type="radio"
              name={groupName}
              value={name}
              checked={name === value}
              disabled={isDisabled}
              onChange={() => onChange(name)}
              className="mt-0.5 size-4 shrink-0 accent-foreground"
            />
            <span className="min-w-0">
              <span className="block text-sm font-medium">{providerLabel(name, messages)}</span>
              <span className="block text-xs text-muted">{messages.ttsProvider.hints[name]}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
