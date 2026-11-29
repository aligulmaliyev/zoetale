"use client";

import { Alert } from "@/components/ui/alert";
import { formatList } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { CharacterRead } from "@/lib/api-client";

/** Shown when another character (or the narrator) speaks with the same voice. */
export function SharedVoiceWarning({
  character,
  isCompact = false,
}: {
  character: Pick<CharacterRead, "shares_voice_with">;
  isCompact?: boolean;
}) {
  const messages = useMessages();
  const { locale } = useLocale();
  if (character.shares_voice_with.length === 0) {
    return null;
  }
  const text = messages.character.sharesVoice(formatList(character.shares_voice_with, locale));
  if (isCompact) {
    return <p className="text-xs text-accent-strong">{text}</p>;
  }
  return (
    <Alert tone="warning" title={text}>
      {messages.character.sharesVoiceHint}
    </Alert>
  );
}
