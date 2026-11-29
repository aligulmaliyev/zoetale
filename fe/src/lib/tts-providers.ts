import type { Messages } from "@/i18n/messages";
import { unavailableText } from "@/lib/error-message";
import type { AudioTag, TtsProviderName, TtsProviderRead, VoiceRead } from "@/lib/api-client";

/** Gemini voices: prebuilt names or designed `voice_...` IDs, paid with the user's key. */
export const GEMINI_TTS: TtsProviderName = "gemini";
/** M28: ElevenLabs voices of the platform's account, paid by the platform. */
export const ELEVENLABS_TTS: TtsProviderName = "elevenlabs";

/** Eleven v3 delivery tags a dialogue line may carry (the server's `AudioTag`). */
export const AUDIO_TAGS = [
  "whispers",
  "laughs",
  "sighs",
  "exhales",
  "sarcastic",
  "curious",
  "excited",
  "crying",
  "mischievously",
] as const satisfies readonly AudioTag[];
export const MAX_AUDIO_TAGS = 2;

/** A new voice (and, M28, provider) for a project or a series narrator. */
export interface VoiceChoice {
  voiceName: string;
  ttsProvider?: TtsProviderName;
}

/** An ElevenLabs voice ID: 20 letters and digits (the server's `is_elevenlabs_voice_id`). */
export function isElevenLabsVoiceId(voiceId: string): boolean {
  return /^[A-Za-z0-9]{20}$/.test(voiceId);
}

/**
 * What a voice is called in the interface: a Gemini voice by its ID ("Kore"), an ElevenLabs
 * voice by its name (its ID is 20 random letters and digits). A voice the list lacks (or a list
 * not loaded yet) keeps its ID.
 */
export function voiceDisplayName(
  voiceId: string,
  provider: TtsProviderName,
  voices: readonly Pick<VoiceRead, "short_name" | "friendly_name">[] | undefined,
): string {
  if (provider === GEMINI_TTS) {
    return voiceId;
  }
  return voices?.find((voice) => voice.short_name === voiceId)?.friendly_name ?? voiceId;
}

export function providerLabel(name: TtsProviderName, messages: Messages): string {
  return messages.ttsProvider.names[name];
}

/** False while loading: voices are fetched only once the provider is known to be available. */
export function isTtsAvailable(
  providers: TtsProviderRead[] | undefined,
  name: TtsProviderName = GEMINI_TTS,
): boolean {
  return providers?.find((provider) => provider.name === name)?.is_available ?? false;
}

/** "Gemini TTS is unavailable: GEMINI_API_KEY is not set.", or null when it is available. */
export function ttsUnavailableReason(
  providers: TtsProviderRead[] | undefined,
  messages: Messages,
  name: TtsProviderName = GEMINI_TTS,
): string | null {
  const status = providers?.find((provider) => provider.name === name);
  if (status === undefined || status.is_available) {
    return null;
  }
  return messages.ttsProvider.unavailableReason(
    providerLabel(status.name, messages),
    unavailableText(status, messages),
  );
}

/**
 * The providers a series or project can speak with: the available ones and the one it uses
 * now, in the server's order. A selector is shown only when there are two or more.
 */
export function choosableProviders(
  providers: TtsProviderRead[] | undefined,
  current: TtsProviderName,
): TtsProviderName[] {
  return (providers ?? [])
    .filter((provider) => provider.is_available || provider.name === current)
    .map((provider) => provider.name);
}

/** A tag added (at most two, in the order chosen) or removed. */
export function toggleAudioTag(tags: readonly AudioTag[], tag: AudioTag): AudioTag[] {
  if (tags.includes(tag)) {
    return tags.filter((item) => item !== tag);
  }
  return tags.length >= MAX_AUDIO_TAGS ? [...tags] : [...tags, tag];
}

/** ElevenLabs labels that say nothing to a listener ("standard" accent, "none"). */
const SILENT_VOICE_TAGS = new Set(["standard", "none", ""]);

/** At most this many tags under an ElevenLabs voice's name. */
export const MAX_VOICE_TAGS = 3;

/**
 * M36: an ElevenLabs voice's labels as at most three readable tags: "middle_aged, standard,
 * calm, narrative_story; A calm voice…" becomes ["Middle aged", "Calm", "Narration"]. Known
 * labels come from the catalogue; others are written out ("social_media" → "Social media").
 */
export function readableVoiceTags(description: string, messages: Messages): string[] {
  const labels = description.split(";")[0] ?? "";
  const known: Record<string, string> = messages.voiceGallery.tags;
  const tags: string[] = [];
  for (const raw of labels.split(",")) {
    const label = raw.trim().toLowerCase();
    if (SILENT_VOICE_TAGS.has(label)) {
      continue;
    }
    const words = label.replace(/[_-]+/g, " ");
    const tag = known[label] ?? words.charAt(0).toUpperCase() + words.slice(1);
    if (!tags.includes(tag)) {
      tags.push(tag);
    }
    if (tags.length === MAX_VOICE_TAGS) {
      break;
    }
  }
  return tags;
}

/** M36: whether a voice matches what was typed in the gallery's search (name, ID, tags). */
export function matchesVoiceSearch(texts: readonly string[], query: string): boolean {
  const needle = query.trim().toLocaleLowerCase();
  return needle === "" || texts.some((text) => text.toLocaleLowerCase().includes(needle));
}
