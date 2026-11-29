"use client";

import { useId, useState } from "react";

import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useJob } from "@/hooks/use-job-polling";
import { useVoices } from "@/hooks/use-project";
import {
  useApplyVoiceSuggestion,
  useSuggestVoices,
  useVoiceDesignStatus,
  useVoiceSuggestions,
} from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import { unavailableText } from "@/lib/error-message";
import {
  mediaUrl,
  type CharacterChangeRead,
  type CharacterRead,
  type JobRead,
  type SeriesRead,
} from "@/lib/api-client";
import { GEMINI_TTS, providerLabel, voiceDisplayName } from "@/lib/tts-providers";

interface VoiceSuggestionsPanelProps {
  series: SeriesRead;
  character: CharacterRead;
  /** The series' active jobs (the studio polls them). */
  activeJobs: JobRead[];
  isDisabled: boolean;
  onChanged: (result: CharacterChangeRead) => void;
}

/**
 * Suggested voices: Gemini ranks the prebuilt voices for the character and each speaks the
 * same in-character line. "Use this voice" switches to it and discards the rest. Optionally a
 * Voice Design candidate speaks the line too (it appears in the Voice Design panel).
 */
export function VoiceSuggestionsPanel({
  series,
  character,
  activeJobs,
  isDisabled,
  onChanged,
}: VoiceSuggestionsPanelProps) {
  const messages = useMessages();
  const text = messages.voiceSuggestions;
  const headingId = useId();
  const checkboxId = useId();
  const [includeDesigned, setIncludeDesigned] = useState(false);
  const [lastJobId, setLastJobId] = useState<string | null>(null);
  const suggestions = useVoiceSuggestions(character.id);
  const designStatus = useVoiceDesignStatus();
  const suggest = useSuggestVoices(series.id);
  const apply = useApplyVoiceSuggestion(series.id);
  const lastJob = useJob(lastJobId);

  const isSuggesting =
    suggest.isPending ||
    activeJobs.some((job) => job.job_type === "suggest_voices" && job.target_id === character.id);
  // Designed voices are Gemini voices (M28: not offered to an ElevenLabs series).
  const isGeminiSeries = series.tts_provider === GEMINI_TTS;
  // ElevenLabs suggestions are voice IDs: shown by the voices' names (the list is cached).
  const voices = useVoices(series.tts_provider, series.language, { enabled: !isGeminiSeries });
  const isDesignAvailable = isGeminiSeries && (designStatus.data?.is_available ?? false);
  const isBusy = isDisabled || apply.isPending;
  const list = suggestions.data ?? [];
  const skipped = lastJob.data?.result?.designed_voice_skipped;

  function handleSuggest() {
    suggest.mutate(
      { characterId: character.id, includeDesignedVoice: includeDesigned && isDesignAvailable },
      { onSuccess: (job) => setLastJobId(job.id) },
    );
  }

  const error = suggest.error ?? apply.error;

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-3 rounded-control border border-border p-3"
    >
      <div>
        <h4 id={headingId} className="text-sm font-semibold">
          {text.title}
        </h4>
        <p className="mt-0.5 text-xs text-muted-strong">
          {text.intro(providerLabel(series.tts_provider, messages))}
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        {isGeminiSeries ? (
          <div className="flex flex-col gap-0.5">
            <label htmlFor={checkboxId} className="flex items-center gap-2 text-sm">
              <input
                id={checkboxId}
                type="checkbox"
                checked={includeDesigned && isDesignAvailable}
                onChange={(event) => setIncludeDesigned(event.target.checked)}
                disabled={isBusy || isSuggesting || !isDesignAvailable}
                className="accent-accent"
              />
              {text.includeDesigned}
            </label>
            <p className="text-xs text-muted">
              {designStatus.data && !designStatus.data.is_available
                ? text.designUnavailable(unavailableText(designStatus.data, messages))
                : text.includeDesignedHint}
            </p>
          </div>
        ) : (
          <span />
        )}
        <Button
          variant={list.length === 0 ? "primary" : "secondary"}
          onClick={handleSuggest}
          isLoading={isSuggesting}
          disabled={isBusy}
        >
          {isSuggesting ? text.suggesting : list.length === 0 ? text.suggest : text.suggestAgain}
        </Button>
      </div>

      {isSuggesting && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted">
          <Spinner className="size-3" />
          {text.suggesting}
        </p>
      )}
      {lastJob.data?.status === "failed" && (
        <Alert tone="error" onDismiss={() => setLastJobId(null)}>
          {text.failed(lastJob.data.error_message)}
        </Alert>
      )}
      {typeof skipped === "string" && (
        <Alert tone="warning" onDismiss={() => setLastJobId(null)}>
          {text.designSkipped(skipped)}
        </Alert>
      )}
      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            suggest.reset();
            apply.reset();
          }}
        />
      )}

      {list.length > 0 && (
        <div className="flex flex-col gap-2">
          <h5 className="text-xs font-semibold text-muted-strong">{text.listTitle}</h5>
          <ol className="flex flex-col gap-2">
            {list.map((suggestion) => {
              const isCurrent = suggestion.voice_name === character.voice_name;
              const voiceName = voiceDisplayName(
                suggestion.voice_name,
                series.tts_provider,
                voices.data,
              );
              const isApplying = apply.isPending && apply.variables.suggestionId === suggestion.id;
              return (
                <li
                  key={suggestion.id}
                  aria-label={text.suggestion(suggestion.rank, voiceName)}
                  className="flex flex-col gap-2 rounded-control bg-surface-subtle p-3"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-sm font-medium">
                      {suggestion.rank}. {voiceName}
                    </p>
                    {isCurrent && (
                      <span className="text-xs text-success-strong">{text.current}</span>
                    )}
                  </div>
                  <p className="text-sm break-words text-muted-strong">{suggestion.reason}</p>
                  <p className="text-xs break-words italic">“{suggestion.sample_text}”</p>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <audio
                      controls
                      preload="none"
                      src={mediaUrl(suggestion.sample_url)}
                      aria-label={text.sampleLabel(voiceName)}
                      className="h-9 w-full max-w-md"
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() =>
                        apply.mutate(
                          { characterId: character.id, suggestionId: suggestion.id },
                          { onSuccess: onChanged },
                        )
                      }
                      isLoading={isApplying}
                      disabled={isBusy}
                    >
                      {isApplying ? text.using : text.use}
                    </Button>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </section>
  );
}
