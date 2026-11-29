"use client";

import { useEffect, useId, useRef, useState } from "react";

import { ErrorAlert } from "@/components/ui/alert";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Spinner } from "@/components/ui/spinner";
import { useVoiceSamplePlayer } from "@/hooks/use-voice-samples";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { TtsProviderName, VoiceRead } from "@/lib/api-client";
import {
  GEMINI_TTS,
  matchesVoiceSearch,
  readableVoiceTags,
  voiceDisplayName,
} from "@/lib/tts-providers";

/** M36: from this many voices on, the gallery offers a search. */
const SEARCH_FROM_VOICES = 8;

interface VoiceGalleryProps {
  /** The provider's voices (prebuilt: each can be heard before choosing). */
  voices: VoiceRead[];
  /** The chosen voice. */
  value: string;
  /** The saved voice (default: `value`); one the list lacks (a designed voice) stays listed
   * first, without a sample, so it can be chosen again. */
  savedVoice?: string;
  /** The samples are spoken in it. */
  language: string;
  label: string;
  onChange: (voiceName: string) => void;
  isDisabled?: boolean;
  /** Extra lines under the list (loading, availability). */
  hints?: string[];
  error?: string;
  /** Whose voices these are (M28): ElevenLabs voices show their names and play their own
   * previews; Gemini voices show their IDs and get a sample made on demand. */
  provider?: TtsProviderName;
  /** M36: a shorter list (forms where the voice is one field among many). */
  isCompact?: boolean;
}

/** Choose a voice by ear: every voice with a play button, the chosen one marked. */
export function VoiceGallery({
  voices,
  value,
  savedVoice = value,
  language,
  label,
  onChange,
  isDisabled = false,
  hints = [],
  error,
  provider = GEMINI_TTS,
  isCompact = false,
}: VoiceGalleryProps) {
  const messages = useMessages();
  const text = messages.voiceGallery;
  const groupName = useId();
  const hintId = useId();
  const player = useVoiceSamplePlayer(language, provider);
  const listRef = useRef<HTMLUListElement>(null);
  const hasVoices = voices.length > 0;
  const [query, setQuery] = useState("");
  const searchId = useId();
  // M36: an ElevenLabs voice shows at most three readable tags; a Gemini voice its description.
  const describe = (voice: VoiceRead) =>
    provider === GEMINI_TTS
      ? voice.description
      : readableVoiceTags(voice.description, messages).join(" · ");
  const shownVoices = voices.filter((voice) =>
    matchesVoiceSearch(
      [voiceDisplayName(voice.short_name, provider, voices), voice.short_name, describe(voice)],
      query,
    ),
  );

  // Once the voices arrive, scroll the list (not the page) to the chosen one.
  useEffect(() => {
    const list = listRef.current;
    const chosen = list?.querySelector<HTMLElement>("[data-chosen]");
    if (list && chosen && hasVoices) {
      // The list is the offset parent (`relative`), so offsetTop is within it.
      list.scrollTop = chosen.offsetTop - (list.clientHeight - chosen.offsetHeight) / 2;
    }
  }, [hasVoices]);
  // A saved voice the list lacks: a designed Gemini voice, or an ElevenLabs voice gone from the
  // account (not one whose list is still loading: it would show its raw ID meanwhile).
  const hasCustomVoice =
    savedVoice !== "" &&
    (provider === GEMINI_TTS || hasVoices) &&
    !voices.some((voice) => voice.short_name === savedVoice);

  return (
    <fieldset className="flex min-w-0 flex-col gap-2" aria-describedby={hintId}>
      <legend className="mb-2 text-sm font-medium">{label}</legend>
      {voices.length >= SEARCH_FROM_VOICES && (
        <div className="flex items-center gap-2">
          <label htmlFor={searchId} className="sr-only">
            {text.search}
          </label>
          <div className="relative min-w-0 flex-1">
            <Icon
              name="search"
              className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted"
            />
            <input
              id={searchId}
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={text.searchPlaceholder}
              className={`min-h-control-lg w-full rounded-control border border-border-strong bg-surface-inset pr-2 pl-7 text-sm ${FOCUS_RING}`}
            />
          </div>
        </div>
      )}
      {/* Laid out by its own width, so it also fits the studio's inspector. */}
      <div className="@container">
        <ul
          ref={listRef}
          className={`relative grid ${isCompact ? "max-h-56" : "max-h-80"} gap-2 overflow-y-auto rounded-control border border-border bg-surface-inset p-2 @md:grid-cols-2 @4xl:grid-cols-3`}
        >
          {hasCustomVoice && (
            <VoiceOption
              groupName={groupName}
              name={savedVoice}
              description={text.customVoice}
              isSelected={savedVoice === value}
              isDisabled={isDisabled}
              onSelect={() => onChange(savedVoice)}
            />
          )}
          {shownVoices.map((voice) => {
            const name = voice.short_name;
            const isLoading = player.loadingVoice === name;
            const isPlaying = player.playingVoice === name;
            const canListen = provider === GEMINI_TTS || voice.sample_url !== null;
            const label = voiceDisplayName(name, provider, voices);
            return (
              <VoiceOption
                key={name}
                groupName={groupName}
                name={name}
                label={label}
                description={describe(voice)}
                isSelected={name === value}
                isDisabled={isDisabled}
                onSelect={() => onChange(name)}
                listen={
                  <button
                    type="button"
                    disabled={!canListen}
                    onClick={() => void player.toggle(voice)}
                    aria-label={listenLabel(text, label, {
                      canListen,
                      isLoading,
                      isPlaying,
                      noSample: messages.ttsProvider.noSample,
                    })}
                    title={listenLabel(text, label, {
                      canListen,
                      isLoading,
                      isPlaying,
                      noSample: messages.ttsProvider.noSample,
                    })}
                    aria-pressed={isPlaying}
                    className={`flex size-9 shrink-0 items-center justify-center rounded-pill border border-border-strong/60 text-foreground hover:bg-surface-subtle disabled:cursor-not-allowed disabled:opacity-40 ${FOCUS_RING} ${
                      isPlaying ? "bg-surface-subtle" : ""
                    }`}
                  >
                    {isLoading ? (
                      <Spinner />
                    ) : (
                      <Icon name={isPlaying ? "pause" : "play"} className="size-4" />
                    )}
                  </button>
                }
              />
            );
          })}
        </ul>
      </div>
      {query.trim() !== "" && shownVoices.length === 0 && (
        <p role="status" className="text-xs text-muted">
          {text.noMatch}
        </p>
      )}
      <div id={hintId} className="flex flex-col gap-0.5 text-xs text-muted">
        {hints.map((hint) => (
          <p key={hint}>{hint}</p>
        ))}
        {voices.length > 0 && <p>{provider === GEMINI_TTS ? text.hint : text.previewHint}</p>}
      </div>
      {error && <p className="text-xs font-medium text-danger">{error}</p>}
      {player.error !== null && <ErrorAlert error={player.error} onDismiss={player.dismissError} />}
    </fieldset>
  );
}

function listenLabel(
  text: Messages["voiceGallery"],
  name: string,
  state: { canListen: boolean; isLoading: boolean; isPlaying: boolean; noSample: string },
): string {
  if (!state.canListen) {
    return state.noSample;
  }
  if (state.isLoading) {
    return text.making(name);
  }
  return state.isPlaying ? text.stop(name) : text.listen(name);
}

interface VoiceOptionProps {
  groupName: string;
  name: string;
  /** Shown instead of the ID and names the radio (M28: an ElevenLabs voice's name). */
  label?: string;
  description: string;
  isSelected: boolean;
  isDisabled: boolean;
  onSelect: () => void;
  listen?: React.ReactNode;
}

function VoiceOption({
  groupName,
  name,
  label = name,
  description,
  isSelected,
  isDisabled,
  onSelect,
  listen,
}: VoiceOptionProps) {
  // The radio is named by the voice's name alone (an ElevenLabs voice: its name, never its ID);
  // its description is read as the description.
  const nameId = useId();
  const descriptionId = useId();
  return (
    <li
      data-chosen={isSelected ? "" : undefined}
      className={`flex items-center gap-2 rounded-control border px-2 py-1 ${
        isSelected ? "border-border-strong bg-surface shadow-low" : "border-transparent"
      }`}
    >
      <label
        className={`flex min-h-10 min-w-0 flex-1 items-center gap-3 rounded-control px-1 has-focus-visible:outline-2 has-focus-visible:outline-focus ${
          isDisabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"
        }`}
      >
        <input
          type="radio"
          name={groupName}
          value={name}
          checked={isSelected}
          disabled={isDisabled}
          onChange={onSelect}
          aria-labelledby={nameId}
          aria-describedby={description ? descriptionId : undefined}
          className="size-4 shrink-0 accent-foreground"
        />
        <span className="min-w-0">
          <span id={nameId} className="block truncate text-sm font-medium">
            {label}
          </span>
          {description && (
            <span id={descriptionId} className="block truncate text-xs text-muted">
              {description}
            </span>
          )}
        </span>
        {isSelected && <Icon name="check" className="ml-auto size-4 shrink-0 text-foreground" />}
      </label>
      {listen}
    </li>
  );
}
