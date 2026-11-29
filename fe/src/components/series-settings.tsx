"use client";

import { DeletionSize } from "@/components/deletion-dialogs";
import { SpeechPaceChoice } from "@/components/speech-pace-choice";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";

import { InvalidationNotice, mergeInvalidations } from "@/components/invalidation-notice";
import { NarrationStyleEditor } from "@/components/narration-style-editor";
import { PronunciationEditor } from "@/components/pronunciation-editor";
import { SeriesStandardsForm } from "@/components/series-form";
import { StageLoadError } from "@/components/stage-layout";
import { StyleImageUploader } from "@/components/style-image-uploader";
import { VoicePicker } from "@/components/voice-picker";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  useDeleteSeries,
  useEpisodes,
  useSeries,
  useUpdateSeries,
  useVoiceDesignStatus,
} from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import { unavailableText } from "@/lib/error-message";
import type {
  InvalidationRead,
  ProjectSummary,
  PronunciationEntry,
  SeriesRead,
  SpeechPace,
} from "@/lib/api-client";
import type { VoiceChoice } from "@/lib/tts-providers";
import { routes } from "@/lib/routes";

/** Language and aspect ratio are fixed once a design version or an episode scene exists. */
export function isLanguageLocked(series: SeriesRead, episodes: ProjectSummary[]): boolean {
  return (
    series.characters.some((character) => character.designs.length > 0) ||
    episodes.some((episode) => episode.scene_count > 0)
  );
}

export function SeriesSettings({ seriesId }: { seriesId: string }) {
  const series = useSeries(seriesId);
  const episodes = useEpisodes(seriesId);

  if (series.isPending || episodes.isPending) {
    return (
      <div aria-hidden="true" className="flex flex-col gap-4">
        <div className="h-96 animate-pulse border-y border-border bg-surface-subtle" />
      </div>
    );
  }
  if (series.error || episodes.error) {
    return (
      <StageLoadError
        error={series.error ?? episodes.error}
        onRetry={() => {
          void series.refetch();
          void episodes.refetch();
        }}
      />
    );
  }
  return <SettingsEditor series={series.data} episodes={episodes.data} />;
}

function SettingsEditor({ series, episodes }: { series: SeriesRead; episodes: ProjectSummary[] }) {
  const messages = useMessages();
  const router = useRouter();
  const updateVoice = useUpdateSeries(series.id);
  const updateStyle = useUpdateSeries(series.id);
  const updatePronunciations = useUpdateSeries(series.id);
  const updatePace = useUpdateSeries(series.id);
  const deleteSeries = useDeleteSeries();
  const [invalidations, setInvalidations] = useState<InvalidationRead[]>([]);
  const [isConfirmingDelete, setIsConfirmingDelete] = useState(false);

  function handleSaveVoice(choice: VoiceChoice) {
    updateVoice.mutate(
      choice.ttsProvider === undefined
        ? { voice_name: choice.voiceName }
        : // M28: a new provider; no voice picked means its default one.
          {
            tts_provider: choice.ttsProvider,
            ...(choice.voiceName === "" ? {} : { voice_name: choice.voiceName }),
          },
      {
        onSuccess: (result) =>
          setInvalidations((current) => mergeInvalidations(current, result.invalidations)),
      },
    );
  }

  function handleSaveStyle(narrationStyle: string) {
    updateStyle.mutate(
      { narration_style: narrationStyle },
      {
        onSuccess: (result) =>
          setInvalidations((current) => mergeInvalidations(current, result.invalidations)),
      },
    );
  }

  function handleSavePace(pace: SpeechPace) {
    updatePace.mutate(
      { speech_pace: pace },
      {
        onSuccess: (result) =>
          setInvalidations((current) => mergeInvalidations(current, result.invalidations)),
      },
    );
  }

  function handleSavePronunciations(pronunciations: PronunciationEntry[]) {
    updatePronunciations.mutate(
      { pronunciations },
      {
        onSuccess: (result) =>
          setInvalidations((current) => mergeInvalidations(current, result.invalidations)),
      },
    );
  }

  function handleDelete() {
    deleteSeries.mutate(series.id, {
      onSuccess: () => router.push(routes.allSeries),
      onSettled: () => setIsConfirmingDelete(false),
    });
  }

  return (
    <div className="flex flex-col gap-6">
      <SettingsSection
        title={messages.settings.standardsTitle}
        intro={messages.settings.standardsIntro}
      >
        <SeriesStandardsForm series={series} isLocked={isLanguageLocked(series, episodes)} />
      </SettingsSection>

      <SettingsSection title={messages.styleImages.title}>
        <StyleImageUploader seriesId={series.id} images={series.style_images} />
      </SettingsSection>

      <SettingsSection title={messages.settings.voiceTitle} intro={messages.settings.voiceIntro}>
        <div className="flex flex-col gap-4">
          <InvalidationNotice
            invalidations={invalidations}
            onDismiss={() => setInvalidations([])}
          />
          <VoicePicker
            language={series.language}
            voiceName={series.voice_name}
            provider={series.tts_provider}
            switchBody={messages.ttsProvider.switchBody}
            isSaving={updateVoice.isPending}
            error={updateVoice.error}
            onSave={handleSaveVoice}
            voiceLabelText={messages.seriesFields.narratorVoice}
          />
          <DesignedVoicesCount />
          <NarrationStyleEditor
            narrationStyle={series.narration_style}
            isSaving={updateStyle.isPending}
            error={updateStyle.error}
            onSave={handleSaveStyle}
          />
          <SpeechPaceChoice
            value={
              updatePace.isPending
                ? (updatePace.variables?.speech_pace ?? series.speech_pace)
                : series.speech_pace
            }
            onChange={handleSavePace}
            isDisabled={updatePace.isPending}
          />
          {updatePace.error && <ErrorAlert error={updatePace.error} />}
          <PronunciationEditor
            entries={series.pronunciations}
            isSaving={updatePronunciations.isPending}
            error={updatePronunciations.error}
            onSave={handleSavePronunciations}
            provider={series.tts_provider}
          />
        </div>
      </SettingsSection>

      <section
        aria-labelledby="danger-heading"
        className="flex flex-col gap-3 rounded-card border border-danger/70 p-4 sm:flex-row sm:items-center sm:p-5"
      >
        <div className="min-w-0 flex-1">
          <h2 id="danger-heading" className="text-base font-semibold text-danger-strong">
            {messages.settings.dangerTitle}
          </h2>
          <p className="mt-1 text-sm text-muted-strong">{messages.settings.dangerBody}</p>
        </div>
        <Button
          variant="danger"
          onClick={() => setIsConfirmingDelete(true)}
          isLoading={deleteSeries.isPending}
          className="shrink-0 self-start sm:self-center"
        >
          {messages.settings.deleteButton}
        </Button>
      </section>
      {deleteSeries.error && (
        <ErrorAlert error={deleteSeries.error} onDismiss={() => deleteSeries.reset()} />
      )}

      <ConfirmDialog
        isOpen={isConfirmingDelete}
        title={messages.settings.deleteTitle}
        confirmLabel={messages.settings.deleteButton}
        isConfirming={deleteSeries.isPending}
        onConfirm={handleDelete}
        onCancel={() => setIsConfirmingDelete(false)}
      >
        {messages.settings.deleteBody(series.title, episodes.length)}
        <DeletionSize item={{ type: "series", id: series.id }} isOpen={isConfirmingDelete} />
      </ConfirmDialog>
    </div>
  );
}

function SettingsSection({
  title,
  intro,
  children,
}: {
  title: string;
  intro?: string;
  children: ReactNode;
}) {
  return (
    <section className="flex flex-col gap-5 border-y border-border py-6">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        {intro && <p className="mt-1 text-sm text-muted-strong">{intro}</p>}
      </div>
      {children}
    </section>
  );
}

/** "Designed voices: N / 200": Voice Design voices stored on Google (app-wide quota). */
export function DesignedVoicesCount() {
  const messages = useMessages();
  const status = useVoiceDesignStatus();
  if (!status.data) {
    return null;
  }
  const { stored_count, max_stored_voices, is_available } = status.data;
  const ratio = stored_count / max_stored_voices;
  return (
    <div className="flex flex-col gap-1 rounded-control bg-surface-subtle px-3 py-2">
      <p className={`text-sm font-medium tabular-nums ${ratio >= 0.9 ? "text-accent-strong" : ""}`}>
        {messages.settings.designedVoices(stored_count, max_stored_voices)}
      </p>
      <p className="text-xs text-muted">
        {is_available
          ? messages.settings.designedVoicesHint(max_stored_voices)
          : messages.settings.designedVoicesUnavailable(unavailableText(status.data, messages))}
      </p>
    </div>
  );
}
