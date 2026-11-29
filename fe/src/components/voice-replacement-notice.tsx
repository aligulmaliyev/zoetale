"use client";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import type { VoiceReplacementRead } from "@/lib/api-client";

interface VoiceReplacementNoticeProps {
  replacements: VoiceReplacementRead[];
  isDismissing: boolean;
  dismissError: unknown;
  onDismiss: (ids: string[]) => void;
  /** A voice's name in the interface (`useVoiceNames`); its ID when left out. */
  voiceName?: (voiceId: string) => string;
}

/** Every voice a list of replacements names, for `useVoiceNames`. */
export function replacedVoices(replacements: VoiceReplacementRead[]): string[] {
  return replacements.flatMap((item) => [item.previous_voice, item.new_voice]);
}

/** "Mira: en-US-GuyNeural → Achernar", one line per voice: voices never change silently (an
 * ElevenLabs voice by its name). The notice stays until the user dismisses it (on the server). */
export function VoiceReplacementNotice({
  replacements,
  isDismissing,
  dismissError,
  onDismiss,
  voiceName = (voiceId) => voiceId,
}: VoiceReplacementNoticeProps) {
  const messages = useMessages();
  if (replacements.length === 0) {
    return null;
  }
  const text = messages.voiceReplacements;
  const reasons = [...new Set(replacements.map((item) => item.reason))];
  return (
    <Alert tone="warning" title={text.title}>
      {reasons.map((reason) => (
        <p key={reason}>{text.reasons[reason]}</p>
      ))}
      <ul className="mt-1 list-disc space-y-0.5 pl-5 font-mono text-xs">
        {replacements.map((item) => (
          <li key={item.id}>
            {messages.invalidations.voiceReplaced(
              item.character_name ?? text.narrator,
              voiceName(item.previous_voice),
              voiceName(item.new_voice),
            )}
          </li>
        ))}
      </ul>
      <div className="mt-2 flex flex-col gap-2">
        <Button
          size="sm"
          className="self-start"
          isLoading={isDismissing}
          onClick={() => onDismiss(replacements.map((item) => item.id))}
        >
          {isDismissing ? text.dismissing : text.dismiss}
        </Button>
        {dismissError !== null && dismissError !== undefined && <ErrorAlert error={dismissError} />}
      </div>
    </Alert>
  );
}
