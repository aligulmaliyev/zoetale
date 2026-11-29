"use client";

import { useId, useState, type FormEvent } from "react";

import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { SharedVoiceWarning } from "@/components/shared-voice-warning";
import { SpeechPaceChoice } from "@/components/speech-pace-choice";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { VoiceGallery } from "@/components/voice-gallery";
import { useJob } from "@/hooks/use-job-polling";
import { useTtsProviders, useVoices } from "@/hooks/use-project";
import { usePreviewVoice, useUpdateCharacter } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import {
  mediaUrl,
  voicePreviewFileUrl,
  type CharacterChangeRead,
  type CharacterRead,
  type SeriesRead,
  type SpeechPace,
} from "@/lib/api-client";
import { isTtsAvailable, providerLabel } from "@/lib/tts-providers";

const MAX_VOICE_STYLE_LENGTH = 500;

interface CharacterVoicePanelProps {
  series: SeriesRead;
  character: CharacterRead;
  isDisabled: boolean;
  onChanged: (result: CharacterChangeRead) => void;
}

/** The character's voice (of the series' provider), its style, and a sample to listen to. */
export function CharacterVoicePanel({
  series,
  character,
  isDisabled,
  onChanged,
}: CharacterVoicePanelProps) {
  const messages = useMessages();
  const text = messages.studio.voice;
  const providers = useTtsProviders();
  // If the provider list failed to load, try the voices anyway (the server answers 409).
  const isAvailable = providers.isError || isTtsAvailable(providers.data, series.tts_provider);
  const voices = useVoices(series.tts_provider, series.language, { enabled: isAvailable });
  const updateCharacter = useUpdateCharacter(series.id);
  const [voiceDraft, setVoiceDraft] = useState<string | null>(null);
  const [styleDraft, setStyleDraft] = useState<string | null>(null);
  const [paceDraft, setPaceDraft] = useState<SpeechPace | null>(null);

  const voiceList = voices.data ?? [];
  const voice = voiceDraft ?? character.voice_name;
  const style = styleDraft ?? character.voice_style;
  const pace = paceDraft ?? character.speech_pace;
  const changes = {
    ...(voice !== character.voice_name ? { voice_name: voice } : {}),
    ...(style.trim() !== character.voice_style ? { voice_style: style.trim() } : {}),
    ...(pace !== character.speech_pace ? { speech_pace: pace } : {}),
  };
  const hasChanges = Object.keys(changes).length > 0;
  const isStyleTooLong = style.trim().length > MAX_VOICE_STYLE_LENGTH;
  const provider = providerLabel(series.tts_provider, messages);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!hasChanges || isStyleTooLong) {
      return;
    }
    updateCharacter.mutate(
      { characterId: character.id, changes },
      {
        onSuccess: (result) => {
          setVoiceDraft(null);
          setStyleDraft(null);
          setPaceDraft(null);
          onChanged(result);
        },
      },
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {!character.is_voice_valid && <Alert tone="warning">{text.invalid(provider)}</Alert>}
      <SharedVoiceWarning character={character} />
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <VoiceGallery
          voices={voiceList}
          value={voice}
          savedVoice={character.voice_name}
          language={series.language}
          label={text.voiceLabel}
          provider={series.tts_provider}
          onChange={setVoiceDraft}
          isDisabled={isDisabled || updateCharacter.isPending}
          hints={[
            voices.isLoading
              ? messages.voice.loading
              : voices.isError
                ? messages.voice.loadError
                : provider,
          ]}
        />
        <div className="grid gap-4">
          <Field
            label={text.styleLabel}
            hint={text.styleHint}
            error={
              isStyleTooLong ? messages.narrationStyle.tooLong(MAX_VOICE_STYLE_LENGTH) : undefined
            }
          >
            {(props) => (
              <textarea
                {...props}
                value={style}
                onChange={(event) => setStyleDraft(event.target.value)}
                disabled={isDisabled || updateCharacter.isPending}
                rows={2}
                className={`${TEXTAREA_CLASSES} min-h-10`}
              />
            )}
          </Field>
          <SpeechPaceChoice
            value={pace}
            onChange={setPaceDraft}
            isDisabled={isDisabled || updateCharacter.isPending}
            hint={messages.speechPace.characterHint}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted">{text.changeHint}</p>
          <Button
            type="submit"
            isLoading={updateCharacter.isPending}
            disabled={isDisabled || !hasChanges || isStyleTooLong}
          >
            {updateCharacter.isPending ? text.saving : text.save}
          </Button>
        </div>
        {updateCharacter.error && (
          <ErrorAlert error={updateCharacter.error} onDismiss={() => updateCharacter.reset()} />
        )}
      </form>
      <VoicePreview
        key={character.id}
        seriesId={series.id}
        character={character}
        isDisabled={isDisabled || !isAvailable || hasChanges}
      />
    </div>
  );
}

function VoicePreview({
  seriesId,
  character,
  isDisabled,
}: {
  seriesId: string;
  character: CharacterRead;
  isDisabled: boolean;
}) {
  const messages = useMessages();
  const text = messages.studio.voice;
  const headingId = useId();
  const [sampleText, setSampleText] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const preview = usePreviewVoice(seriesId);
  const job = useJob(jobId);
  const status = job.data?.status;
  const isSpeaking = preview.isPending || status === "queued" || status === "running";

  function handlePreview() {
    setJobId(null);
    preview.mutate(
      { characterId: character.id, text: sampleText.trim() || null },
      { onSuccess: (queued) => setJobId(queued.id) },
    );
  }

  return (
    <section
      aria-labelledby={headingId}
      className="@container flex flex-col gap-3 rounded-control border border-border p-3"
    >
      <h4 id={headingId} className="text-sm font-semibold">
        {text.previewTitle}
      </h4>
      <div className="flex flex-col gap-2 @md:flex-row @md:items-end">
        <div className="min-w-0 flex-1">
          <Field label={text.previewText} hint={text.previewTextHint}>
            {(props) => (
              <input
                {...props}
                value={sampleText}
                onChange={(event) => setSampleText(event.target.value)}
                maxLength={500}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <Button
          variant="primary"
          onClick={handlePreview}
          isLoading={isSpeaking}
          disabled={isDisabled}
          className="shrink-0 @md:mb-5"
        >
          {isSpeaking ? text.previewing : text.preview}
        </Button>
      </div>
      {isSpeaking && (
        <p role="status" className="flex items-center gap-2 text-xs text-muted">
          <Spinner className="size-3" />
          {text.previewing}
        </p>
      )}
      {status === "succeeded" && jobId && (
        <audio
          controls
          autoPlay
          src={mediaUrl(voicePreviewFileUrl(character.id, jobId))}
          aria-label={text.previewLabel(character.name)}
          className="w-full"
        />
      )}
      {status === "failed" && (
        <Alert tone="error">{text.previewFailed(job.data?.error_message ?? null)}</Alert>
      )}
      {preview.error && <ErrorAlert error={preview.error} onDismiss={() => preview.reset()} />}
    </section>
  );
}
