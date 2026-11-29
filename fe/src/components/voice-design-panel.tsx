"use client";

import { useId, useState, type FormEvent } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useJob } from "@/hooks/use-job-polling";
import {
  useApplyVoiceCandidate,
  useDesignVoice,
  useDiscardVoiceCandidate,
  useVoiceCandidates,
  useVoiceDesignStatus,
} from "@/hooks/use-series";
import { formatDate } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { unavailableText } from "@/lib/error-message";
import {
  mediaUrl,
  type CharacterChangeRead,
  type CharacterRead,
  type JobRead,
  type SeriesRead,
} from "@/lib/api-client";

const MAX_PROMPT_LENGTH = 1000;

interface VoiceDesignPanelProps {
  series: SeriesRead;
  character: CharacterRead;
  /** The series' active jobs (the studio polls them). */
  activeJobs: JobRead[];
  isDisabled: boolean;
  onChanged: (result: CharacterChangeRead) => void;
}

/**
 * Voice Design: describe a voice, get a candidate with a sample, then "Use this voice" or
 * "Discard". At most a few candidates wait per character; the character's voice changes only
 * on "Use this voice".
 */
export function VoiceDesignPanel({
  series,
  character,
  activeJobs,
  isDisabled,
  onChanged,
}: VoiceDesignPanelProps) {
  const messages = useMessages();
  const text = messages.voiceDesign;
  const headingId = useId();
  const status = useVoiceDesignStatus();

  let body;
  if (status.data && !status.data.is_available) {
    body = <Alert tone="warning">{text.unavailable(unavailableText(status.data, messages))}</Alert>;
  } else {
    body = (
      <DesignerBody
        series={series}
        character={character}
        activeJobs={activeJobs}
        isDisabled={isDisabled}
        onChanged={onChanged}
      />
    );
  }

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-3 rounded-control border border-border p-3"
    >
      <div>
        <h4 id={headingId} className="text-sm font-semibold">
          {text.title}
        </h4>
        <p className="mt-0.5 text-xs text-muted-strong">{text.intro}</p>
      </div>
      {character.voice_design_prompt && (
        <p className="text-xs text-muted-strong">{text.current(character.voice_design_prompt)}</p>
      )}
      {body}
    </section>
  );
}

function DesignerBody({
  series,
  character,
  activeJobs,
  isDisabled,
  onChanged,
}: VoiceDesignPanelProps) {
  const messages = useMessages();
  const { locale } = useLocale();
  const text = messages.voiceDesign;
  const promptId = useId();
  const hintId = useId();
  const [prompt, setPrompt] = useState("");
  const [lastJobId, setLastJobId] = useState<string | null>(null);
  const candidates = useVoiceCandidates(character.id);
  const design = useDesignVoice(series.id);
  const apply = useApplyVoiceCandidate(series.id);
  const discard = useDiscardVoiceCandidate();
  const lastJob = useJob(lastJobId);

  const openCount = candidates.data?.candidates.length ?? 0;
  const maxOpen = candidates.data?.max_open ?? 3;
  const isDesigning =
    design.isPending ||
    activeJobs.some((job) => job.job_type === "design_voice" && job.target_id === character.id);
  const isFull = openCount >= maxOpen;
  const isBusy = isDisabled || apply.isPending || discard.isPending;

  function handleDesign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    design.mutate(
      { characterId: character.id, prompt: prompt.trim() || null },
      { onSuccess: (job) => setLastJobId(job.id) },
    );
  }

  const error = design.error ?? apply.error ?? discard.error;

  return (
    <div className="flex flex-col gap-3">
      <form onSubmit={handleDesign} className="flex flex-col gap-2">
        <label htmlFor={promptId} className="text-sm font-medium">
          {text.promptLabel}
        </label>
        <textarea
          id={promptId}
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          maxLength={MAX_PROMPT_LENGTH}
          placeholder={text.promptPlaceholder}
          aria-describedby={hintId}
          disabled={isBusy || isDesigning}
          rows={2}
          className={`${TEXTAREA_CLASSES} min-h-16`}
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p id={hintId} className="text-xs text-muted">
            {isFull ? text.limitReached(maxOpen) : text.promptHint}
          </p>
          <Button
            type="submit"
            variant="primary"
            isLoading={isDesigning}
            disabled={isBusy || isFull || candidates.isPending}
          >
            {isDesigning ? text.designing : text.design(openCount, maxOpen)}
          </Button>
        </div>
      </form>

      {isDesigning && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted">
          <Spinner className="size-3" />
          {text.designing}
        </p>
      )}
      {lastJob.data?.status === "failed" && (
        <Alert tone="error" onDismiss={() => setLastJobId(null)}>
          {text.failed(lastJob.data.error_message)}
        </Alert>
      )}
      {error && (
        <ErrorAlert
          error={error}
          onDismiss={() => {
            design.reset();
            apply.reset();
            discard.reset();
          }}
        />
      )}

      {candidates.data && candidates.data.candidates.length > 0 && (
        <div className="flex flex-col gap-2">
          <h5 className="text-xs font-semibold text-muted-strong">{text.candidatesTitle}</h5>
          <ol className="flex flex-col gap-2">
            {candidates.data.candidates.map((candidate, index) => {
              const number = index + 1;
              const isApplying = apply.isPending && apply.variables.candidateId === candidate.id;
              const isDiscarding =
                discard.isPending && discard.variables.candidateId === candidate.id;
              return (
                <li
                  key={candidate.id}
                  aria-label={text.candidate(number)}
                  className="flex flex-col gap-2 rounded-control bg-surface-subtle p-3"
                >
                  <p className="text-sm break-words">“{candidate.prompt}”</p>
                  {candidate.sample_url ? (
                    <audio
                      controls
                      preload="none"
                      src={mediaUrl(candidate.sample_url)}
                      aria-label={text.sampleLabel(number)}
                      className="h-9 w-full max-w-md"
                    />
                  ) : (
                    <p className="text-xs text-muted">{text.sampleNotReady}</p>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs text-muted">
                      {text.expires(formatDate(candidate.expires_at, locale))}
                    </p>
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() =>
                          discard.mutate({ characterId: character.id, candidateId: candidate.id })
                        }
                        isLoading={isDiscarding}
                        disabled={isBusy}
                      >
                        {isDiscarding ? text.discarding : text.discard}
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() =>
                          apply.mutate(
                            { characterId: character.id, candidateId: candidate.id },
                            { onSuccess: onChanged },
                          )
                        }
                        isLoading={isApplying}
                        disabled={isBusy || candidate.sample_url === null}
                      >
                        {isApplying ? text.using : text.use}
                      </Button>
                    </div>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </div>
  );
}
