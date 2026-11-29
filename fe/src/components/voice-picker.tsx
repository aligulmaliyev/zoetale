"use client";

import { useState, type FormEvent } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TtsProviderChoice } from "@/components/tts-provider-choice";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { VoiceGallery } from "@/components/voice-gallery";
import { useTtsProviders, useVoices } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { TtsProviderName } from "@/lib/api-client";
import {
  choosableProviders,
  isTtsAvailable,
  providerLabel,
  ttsUnavailableReason,
  type VoiceChoice,
} from "@/lib/tts-providers";

interface VoicePickerProps {
  language: string;
  voiceName: string;
  /** The provider the voice belongs to (M28: Gemini or ElevenLabs). */
  provider: TtsProviderName;
  isSaving: boolean;
  error: unknown;
  onSave: (choice: VoiceChoice) => void;
  /** The voice select's label; default "Voice". */
  voiceLabelText?: string;
  /** What switching the provider does here (asked before it is saved). */
  switchBody: string;
}

/**
 * The narrator voice of a project or a series. M28: when more than one provider can be used,
 * the provider is chosen first; switching it is confirmed (the server gives everyone a voice
 * of the new provider). The saved values always come from the server.
 */
export function VoicePicker({
  language,
  voiceName,
  provider,
  isSaving,
  error,
  onSave,
  voiceLabelText,
  switchBody,
}: VoicePickerProps) {
  const messages = useMessages();
  const providers = useTtsProviders();
  const [selectedProvider, setSelectedProvider] = useState<TtsProviderName | null>(null);
  const [selectedVoice, setSelectedVoice] = useState<string | null>(null);
  const [isConfirming, setIsConfirming] = useState(false);

  const choices = choosableProviders(providers.data, provider);
  const activeProvider =
    selectedProvider !== null && choices.includes(selectedProvider) ? selectedProvider : provider;
  const isSwitching = activeProvider !== provider;
  // If the provider list failed to load, try the voices anyway (the server answers 409).
  const isAvailable = providers.isError || isTtsAvailable(providers.data, activeProvider);
  const voices = useVoices(activeProvider, language, { enabled: isAvailable });

  const voiceList = voices.data ?? [];
  const isListed = (name: string | null) =>
    name !== null && voiceList.some((item) => item.short_name === name);
  const voice = isSwitching
    ? isListed(selectedVoice)
      ? (selectedVoice ?? "")
      : ""
    : selectedVoice !== null && (selectedVoice === voiceName || isListed(selectedVoice))
      ? selectedVoice
      : voiceName;
  const isChanged = isSwitching || (voice !== "" && voice !== voiceName);

  function save() {
    setIsConfirming(false);
    onSave(isSwitching ? { voiceName: voice, ttsProvider: activeProvider } : { voiceName: voice });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isChanged) {
      return;
    }
    if (isSwitching) {
      setIsConfirming(true);
      return;
    }
    save();
  }

  const hints: string[] = [];
  const unavailableReason = ttsUnavailableReason(providers.data, messages, activeProvider);
  if (providers.isError) {
    hints.push(messages.ttsProvider.loadError);
  } else if (unavailableReason !== null) {
    hints.push(unavailableReason);
  }
  if (voices.isLoading) {
    hints.push(messages.voice.loading);
  } else if (voices.isError) {
    hints.push(messages.voice.loadError);
  } else if (isAvailable && voices.isSuccess && voiceList.length === 0) {
    hints.push(messages.voice.empty);
  } else if (isSwitching && voice === "") {
    hints.push(messages.ttsProvider.pickVoice);
  } else {
    hints.push(messages.voice.hint);
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <TtsProviderChoice
        choices={choices}
        value={activeProvider}
        isDisabled={isSaving}
        onChange={(name) => {
          setSelectedProvider(name);
          setSelectedVoice(null);
        }}
      />
      <VoiceGallery
        voices={voiceList}
        value={voice}
        savedVoice={isSwitching ? "" : voiceName}
        language={language}
        label={voiceLabelText ?? messages.voice.label}
        onChange={setSelectedVoice}
        isDisabled={isSaving}
        hints={hints}
        provider={activeProvider}
      />
      <div>
        <Button type="submit" isLoading={isSaving} disabled={!isChanged}>
          {isSaving ? messages.voice.saving : messages.voice.save}
        </Button>
      </div>
      {error !== null && error !== undefined && <ErrorAlert error={error} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={messages.ttsProvider.switchTitle(providerLabel(activeProvider, messages))}
        confirmLabel={messages.ttsProvider.switchConfirm}
        confirmVariant="primary"
        onConfirm={save}
        onCancel={() => setIsConfirming(false)}
      >
        <p>{switchBody}</p>
      </ConfirmDialog>
    </form>
  );
}
