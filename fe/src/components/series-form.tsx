"use client";

import { useCreditText } from "@/components/credits";
import { useCreditCost } from "@/hooks/use-billing";
import { SpeechPaceChoice } from "@/components/speech-pace-choice";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";

import { MAX_NARRATION_STYLE_LENGTH } from "@/components/narration-style-editor";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { AdvancedSettings } from "@/components/advanced-settings";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { QualityModeFields } from "@/components/quality-mode-fields";
import { VideoSettingsFields } from "@/components/video-settings-fields";
import { StylePresetChips } from "@/components/style-preset-chips";
import { TtsProviderChoice } from "@/components/tts-provider-choice";
import { VoiceGallery } from "@/components/voice-gallery";
import { useToast } from "@/components/ui/toast";
import { useVideoPricing } from "@/hooks/use-animation";
import { useTtsProviders, useVoices } from "@/hooks/use-project";
import { useDefaultLanguage } from "@/hooks/use-last-language";
import { useCreateSeries, useUpdateSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import { LANGUAGE_CODES, type Messages } from "@/i18n/messages";
import type {
  AmbientMode,
  MouthMotion,
  QualityMode,
  SeriesRead,
  SeriesUpdate,
  SpeechPace,
  TtsProviderName,
  VideoResolution,
} from "@/lib/api-client";
import {
  GEMINI_TTS,
  choosableProviders,
  isTtsAvailable,
  ttsUnavailableReason,
} from "@/lib/tts-providers";
import { rememberLanguage } from "@/lib/last-language";
import { DEFAULT_CREDIT_COST_USD, creditsToUsd, toCredits } from "@/lib/credits";
import { parseSpendingLimit } from "@/lib/video";
import { routes } from "@/lib/routes";

const MIN_DURATION_SECONDS = 10;
const MAX_DURATION_SECONDS = 600;
const MAX_TITLE_LENGTH = 200;
const MAX_WORLD_LENGTH = 4000;
const MAX_SHORT_LENGTH = 500;
const MAX_STYLE_LENGTH = 2000;

type AspectRatio = "16:9" | "9:16";
const ASPECT_RATIOS: AspectRatio[] = ["16:9", "9:16"];

export interface StandardsValues {
  title: string;
  worldDescription: string;
  tone: string;
  targetAudience: string;
  language: string;
  aspectRatio: AspectRatio;
  stylePrompt: string;
  targetDuration: string;
  isSubtitlesEnabled: boolean;
  videoResolution: VideoResolution;
  mouthMotion: MouthMotion;
  ambientMode: AmbientMode;
  /** Typed text: "" is no limit. */
  spendingLimit: string;
  qualityMode: QualityMode;
  imageCandidates: 1 | 2;
  /** M36: clips start as soon as a scene's image and voice are approved (settings only). */
  autoStartClips: boolean;
}

type StandardsErrors = Partial<Record<keyof StandardsValues | "voiceName", string>>;

function valuesOf(series: SeriesRead, creditCostUsd: number): StandardsValues {
  return {
    title: series.title,
    worldDescription: series.world_description,
    tone: series.tone,
    targetAudience: series.target_audience,
    language: series.language,
    aspectRatio: series.aspect_ratio === "9:16" ? "9:16" : "16:9",
    stylePrompt: series.style_prompt,
    targetDuration: String(series.target_episode_duration_seconds),
    isSubtitlesEnabled: series.is_subtitles_enabled,
    videoResolution: series.video_resolution,
    mouthMotion: series.mouth_motion,
    ambientMode: series.ambient_mode,
    // M42: the limit is typed in credits; the API keeps it in dollars.
    spendingLimit:
      series.spending_limit_usd === null
        ? ""
        : String(toCredits(series.spending_limit_usd, creditCostUsd)),
    qualityMode: series.quality_mode,
    imageCandidates: series.image_candidates === 2 ? 2 : 1,
    autoStartClips: series.auto_start_clips,
  };
}

const EMPTY_VALUES: StandardsValues = {
  title: "",
  worldDescription: "",
  tone: "",
  targetAudience: "",
  language: "en-US",
  aspectRatio: "16:9",
  stylePrompt: "",
  targetDuration: "60",
  isSubtitlesEnabled: false,
  videoResolution: "720p",
  // AI clips are not lip-synced (M27): mouths stay closed unless the series says otherwise.
  mouthMotion: "closed",
  // Episodes keep a clip's own sound under the dialogue unless the series says otherwise.
  ambientMode: "keep",
  spendingLimit: "",
  qualityMode: "off",
  imageCandidates: 1,
  autoStartClips: false,
};

export function validateStandards(values: StandardsValues, messages: Messages): StandardsErrors {
  const text = messages.seriesFields.validation;
  const errors: StandardsErrors = {};
  const title = values.title.trim();
  if (title === "") {
    errors.title = text.titleRequired;
  } else if (title.length > MAX_TITLE_LENGTH) {
    errors.title = text.tooLong(MAX_TITLE_LENGTH);
  }
  if (values.worldDescription.length > MAX_WORLD_LENGTH) {
    errors.worldDescription = text.tooLong(MAX_WORLD_LENGTH);
  }
  if (values.tone.length > MAX_SHORT_LENGTH) {
    errors.tone = text.tooLong(MAX_SHORT_LENGTH);
  }
  if (values.targetAudience.length > MAX_SHORT_LENGTH) {
    errors.targetAudience = text.tooLong(MAX_SHORT_LENGTH);
  }
  if (values.stylePrompt.length > MAX_STYLE_LENGTH) {
    errors.stylePrompt = text.tooLong(MAX_STYLE_LENGTH);
  }
  const duration = Number(values.targetDuration);
  if (
    !/^\d+$/.test(values.targetDuration.trim()) ||
    duration < MIN_DURATION_SECONDS ||
    duration > MAX_DURATION_SECONDS
  ) {
    errors.targetDuration = text.durationRange(MIN_DURATION_SECONDS, MAX_DURATION_SECONDS);
  }
  if (parseSpendingLimit(values.spendingLimit) === "invalid") {
    errors.spendingLimit = messages.videoSettings.spendingLimitInvalid;
  }
  return errors;
}

/** Only the standards that differ from the saved series (the PATCH body). */
export function changedStandards(
  series: SeriesRead,
  values: StandardsValues,
  creditCostUsd: number = DEFAULT_CREDIT_COST_USD,
): SeriesUpdate {
  const saved = valuesOf(series, creditCostUsd);
  const changes: SeriesUpdate = {};
  if (values.title.trim() !== saved.title) changes.title = values.title.trim();
  if (values.worldDescription.trim() !== saved.worldDescription)
    changes.world_description = values.worldDescription.trim();
  if (values.tone.trim() !== saved.tone) changes.tone = values.tone.trim();
  if (values.targetAudience.trim() !== saved.targetAudience)
    changes.target_audience = values.targetAudience.trim();
  if (values.language !== saved.language) changes.language = values.language;
  if (values.aspectRatio !== saved.aspectRatio) changes.aspect_ratio = values.aspectRatio;
  if (values.stylePrompt.trim() !== saved.stylePrompt)
    changes.style_prompt = values.stylePrompt.trim();
  if (Number(values.targetDuration) !== series.target_episode_duration_seconds)
    changes.target_episode_duration_seconds = Number(values.targetDuration);
  if (values.isSubtitlesEnabled !== saved.isSubtitlesEnabled)
    changes.is_subtitles_enabled = values.isSubtitlesEnabled;
  if (values.videoResolution !== saved.videoResolution)
    changes.video_resolution = values.videoResolution;
  if (values.mouthMotion !== saved.mouthMotion) changes.mouth_motion = values.mouthMotion;
  if (values.ambientMode !== saved.ambientMode) changes.ambient_mode = values.ambientMode;
  const limit = parseSpendingLimit(values.spendingLimit);
  if (limit !== "invalid" && values.spendingLimit.trim() !== saved.spendingLimit)
    changes.spending_limit_usd = limit === null ? null : creditsToUsd(limit, creditCostUsd);
  if (values.qualityMode !== saved.qualityMode) changes.quality_mode = values.qualityMode;
  if (values.imageCandidates !== saved.imageCandidates)
    changes.image_candidates = values.imageCandidates;
  if (values.autoStartClips !== saved.autoStartClips)
    changes.auto_start_clips = values.autoStartClips;
  return changes;
}

interface StandardsFieldsProps {
  values: StandardsValues;
  errors: StandardsErrors;
  /** Language and aspect ratio are fixed once designs or episode scenes exist. */
  isLocked: boolean;
  isDisabled: boolean;
  onChange: <K extends keyof StandardsValues>(key: K, value: StandardsValues[K]) => void;
  /** M36: offer "start clips early" (an existing series; it is set after creation). */
  hasAutoClips?: boolean;
  /** M36: shown after the essentials (a new series' narrator voice). */
  essentialsExtra?: ReactNode;
  /** M36: shown first under "Advanced" (a new series' voice provider and narration style). */
  advancedExtra?: ReactNode;
}

function StandardsFields({
  values,
  errors,
  isLocked,
  isDisabled,
  onChange,
  hasAutoClips = false,
  essentialsExtra,
  advancedExtra,
}: StandardsFieldsProps) {
  const messages = useMessages();
  const pricing = useVideoPricing();
  const pricePerSecond = pricing.data?.ai.price_per_second_usd ?? null;
  const creditText = useCreditText();
  const fields = messages.seriesFields;
  return (
    <>
      <Field label={fields.title} error={errors.title}>
        {(props) => (
          <input
            {...props}
            value={values.title}
            onChange={(event) => onChange("title", event.target.value)}
            disabled={isDisabled}
            className={INPUT_CLASSES}
            autoComplete="off"
          />
        )}
      </Field>

      <Field
        label={fields.worldDescription}
        hint={fields.worldDescriptionHint}
        error={errors.worldDescription}
      >
        {(props) => (
          <textarea
            {...props}
            value={values.worldDescription}
            onChange={(event) => onChange("worldDescription", event.target.value)}
            disabled={isDisabled}
            rows={3}
            className={`${TEXTAREA_CLASSES} min-h-20`}
          />
        )}
      </Field>

      <div className="grid gap-5 sm:grid-cols-2">
        <Field label={fields.tone} hint={fields.toneHint} error={errors.tone}>
          {(props) => (
            <input
              {...props}
              value={values.tone}
              onChange={(event) => onChange("tone", event.target.value)}
              disabled={isDisabled}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field
          label={fields.targetAudience}
          hint={fields.targetAudienceHint}
          error={errors.targetAudience}
        >
          {(props) => (
            <input
              {...props}
              value={values.targetAudience}
              onChange={(event) => onChange("targetAudience", event.target.value)}
              disabled={isDisabled}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <Field label={fields.language} hint={isLocked ? fields.locked : null}>
          {(props) => (
            <select
              {...props}
              value={values.language}
              onChange={(event) => onChange("language", event.target.value)}
              disabled={isDisabled || isLocked}
              className={INPUT_CLASSES}
            >
              {LANGUAGE_CODES.map((code) => (
                <option key={code} value={code}>
                  {messages.languages[code]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <fieldset className="flex min-w-0 flex-col gap-2" disabled={isDisabled || isLocked}>
          <legend className="mb-2 text-sm font-medium">{fields.aspectRatio}</legend>
          <div className="grid grid-cols-2 gap-2">
            {ASPECT_RATIOS.map((ratio) => (
              <label
                key={ratio}
                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-control py-1 border border-border px-3 text-sm has-checked:border-focus has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60"
              >
                <input
                  type="radio"
                  name="series_aspect_ratio"
                  value={ratio}
                  checked={values.aspectRatio === ratio}
                  onChange={() => onChange("aspectRatio", ratio)}
                  className="accent-accent"
                />
                <span className="min-w-0 break-words">
                  {messages.newProject.aspectRatios[ratio]}
                </span>
              </label>
            ))}
          </div>
          {isLocked && <p className="text-xs text-muted">{fields.locked}</p>}
        </fieldset>
      </div>

      <Field label={fields.stylePrompt} hint={fields.stylePromptHint} error={errors.stylePrompt}>
        {(props) => (
          <textarea
            {...props}
            value={values.stylePrompt}
            onChange={(event) => onChange("stylePrompt", event.target.value)}
            disabled={isDisabled}
            rows={2}
            className={`${TEXTAREA_CLASSES} min-h-16`}
          />
        )}
      </Field>
      <StylePresetChips
        value={values.stylePrompt}
        onPick={(stylePrompt) => onChange("stylePrompt", stylePrompt)}
        isDisabled={isDisabled}
      />

      <div className="grid gap-5 sm:grid-cols-2 sm:items-start">
        <Field
          label={fields.targetDuration}
          hint={fields.targetDurationHint}
          error={errors.targetDuration}
        >
          {(props) => (
            <input
              {...props}
              type="number"
              inputMode="numeric"
              min={MIN_DURATION_SECONDS}
              max={MAX_DURATION_SECONDS}
              step={1}
              value={values.targetDuration}
              onChange={(event) => onChange("targetDuration", event.target.value)}
              disabled={isDisabled}
              className={`${INPUT_CLASSES} sm:max-w-40`}
            />
          )}
        </Field>
        <label className="flex cursor-pointer items-start gap-3 rounded-control border border-border p-3 text-sm sm:mt-6">
          <input
            type="checkbox"
            checked={values.isSubtitlesEnabled}
            onChange={(event) => onChange("isSubtitlesEnabled", event.target.checked)}
            disabled={isDisabled}
            className="mt-0.5 size-4 accent-accent"
          />
          <span className="flex flex-col gap-0.5">
            <span className="font-medium">{fields.subtitles}</span>
            <span className="text-xs text-muted">{fields.subtitlesHint}</span>
          </span>
        </label>
      </div>

      {essentialsExtra}

      <AdvancedSettings hint={messages.advancedSettings.seriesHint}>
        {advancedExtra}
        <VideoSettingsFields
          values={{
            resolution: values.videoResolution,
            mouthMotion: values.mouthMotion,
            ambientMode: values.ambientMode,
          }}
          isDisabled={isDisabled}
          onChange={(key, value) => {
            if (key === "resolution") onChange("videoResolution", value as VideoResolution);
            if (key === "mouthMotion") onChange("mouthMotion", value as MouthMotion);
            if (key === "ambientMode") onChange("ambientMode", value as AmbientMode);
          }}
          spendingLimit={{
            value: values.spendingLimit,
            error: errors.spendingLimit,
            onChange: (value) => onChange("spendingLimit", value),
          }}
        />

        <QualityModeFields
          values={{ qualityMode: values.qualityMode, imageCandidates: values.imageCandidates }}
          isDisabled={isDisabled}
          onChange={(key, value) => {
            if (key === "qualityMode") onChange("qualityMode", value as QualityMode);
            if (key === "imageCandidates") onChange("imageCandidates", value as 1 | 2);
          }}
        />

        {hasAutoClips && (
          <label className="flex cursor-pointer items-start gap-3 rounded-control border border-border p-3 text-sm">
            <input
              type="checkbox"
              checked={values.autoStartClips}
              onChange={(event) => onChange("autoStartClips", event.target.checked)}
              disabled={isDisabled}
              className="mt-0.5 size-4 accent-accent"
            />
            <span className="flex flex-col gap-0.5">
              <span className="font-medium">{messages.autoClips.seriesLabel}</span>
              <span className="text-xs text-muted">
                {messages.autoClips.seriesHint(
                  pricePerSecond === null ? "…" : creditText(pricePerSecond * 60),
                )}
              </span>
            </span>
          </label>
        )}
      </AdvancedSettings>
    </>
  );
}

/** A typed limit in credits as the API's dollars (null: no limit, or not a number). */
function limitOrNull(value: string, creditCostUsd: number): number | null {
  const limit = parseSpendingLimit(value);
  return limit === "invalid" || limit === null ? null : creditsToUsd(limit, creditCostUsd);
}

function useStandardsForm(initial: StandardsValues) {
  const [values, setValues] = useState<StandardsValues>(initial);
  const [errors, setErrors] = useState<StandardsErrors>({});
  function update<K extends keyof StandardsValues>(key: K, value: StandardsValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
    setErrors((current) => ({ ...current, [key]: undefined }));
  }
  return { values, setValues, errors, setErrors, update };
}

/** Creates a series: the standards plus its narrator voice and style. */
export function NewSeriesForm() {
  const messages = useMessages();
  const creditCostUsd = useCreditCost();
  const router = useRouter();
  const createSeries = useCreateSeries();
  // M36: "" until chosen: the last language used here, otherwise the interface's.
  const form = useStandardsForm({ ...EMPTY_VALUES, language: "" });
  const defaultLanguage = useDefaultLanguage();
  const values = { ...form.values, language: form.values.language || defaultLanguage };
  const [selectedVoice, setSelectedVoice] = useState("");
  const [narrationStyle, setNarrationStyle] = useState("");
  const [speechPace, setSpeechPace] = useState<SpeechPace>("normal");
  const providers = useTtsProviders();
  const [selectedProvider, setSelectedProvider] = useState<TtsProviderName>(GEMINI_TTS);
  const providerChoices = choosableProviders(providers.data, GEMINI_TTS);
  const provider = providerChoices.includes(selectedProvider) ? selectedProvider : GEMINI_TTS;
  const voices = useVoices(provider, values.language, {
    // If the provider list failed to load, try the voices anyway (the server answers 409).
    enabled: providers.isError || isTtsAvailable(providers.data, provider),
  });
  const voiceList = voices.data ?? [];
  const voiceName = voiceList.some((voice) => voice.short_name === selectedVoice)
    ? selectedVoice
    : (voiceList[0]?.short_name ?? "");

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors: StandardsErrors = validateStandards(values, messages);
    if (voiceName === "") {
      errors.voiceName = messages.seriesFields.validation.voiceRequired;
    }
    form.setErrors(errors);
    if (Object.values(errors).some(Boolean)) {
      return;
    }
    createSeries.mutate(
      {
        title: values.title.trim(),
        world_description: values.worldDescription.trim(),
        tone: values.tone.trim(),
        target_audience: values.targetAudience.trim(),
        language: values.language,
        aspect_ratio: values.aspectRatio,
        style_prompt: values.stylePrompt.trim(),
        tts_provider: provider,
        voice_name: voiceName,
        narration_style: narrationStyle.trim().slice(0, MAX_NARRATION_STYLE_LENGTH),
        speech_pace: speechPace,
        target_episode_duration_seconds: Number(values.targetDuration),
        is_subtitles_enabled: values.isSubtitlesEnabled,
        video_resolution: values.videoResolution,
        mouth_motion: values.mouthMotion,
        ambient_mode: values.ambientMode,
        spending_limit_usd: limitOrNull(values.spendingLimit, creditCostUsd),
        quality_mode: values.qualityMode,
        image_candidates: values.imageCandidates,
      },
      {
        onSuccess: (series) => {
          rememberLanguage(values.language);
          router.push(routes.series(series.id).characters);
        },
      },
    );
  }

  const fields = messages.seriesFields;
  let voiceHint: string | null = null;
  if (providers.isPending || voices.isLoading) {
    voiceHint = messages.newProject.voicesLoading;
  } else if (ttsUnavailableReason(providers.data, messages, provider) !== null) {
    voiceHint = ttsUnavailableReason(providers.data, messages, provider);
  } else if (voices.isError) {
    voiceHint = messages.newProject.voicesError;
  } else if (voiceList.length === 0) {
    voiceHint = messages.newProject.voicesEmpty;
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-5">
      <StandardsFields
        values={values}
        errors={form.errors}
        isLocked={false}
        isDisabled={createSeries.isPending}
        onChange={form.update}
        essentialsExtra={
          <VoiceGallery
            voices={voiceList}
            value={voiceName}
            language={values.language}
            label={fields.narratorVoice}
            onChange={setSelectedVoice}
            isDisabled={createSeries.isPending}
            hints={voiceHint ? [voiceHint] : []}
            error={form.errors.voiceName}
            provider={provider}
            isCompact
          />
        }
        advancedExtra={
          <>
            <TtsProviderChoice
              choices={providerChoices}
              value={provider}
              isDisabled={createSeries.isPending}
              onChange={setSelectedProvider}
            />
            <SpeechPaceChoice
              value={speechPace}
              onChange={setSpeechPace}
              isDisabled={createSeries.isPending}
              hint={messages.speechPace.newHint}
            />
            <Field label={fields.narrationStyle} hint={messages.narrationStyle.hint}>
              {(props) => (
                <textarea
                  {...props}
                  value={narrationStyle}
                  onChange={(event) => setNarrationStyle(event.target.value)}
                  maxLength={MAX_NARRATION_STYLE_LENGTH}
                  rows={2}
                  className={`${TEXTAREA_CLASSES} min-h-16`}
                />
              )}
            </Field>
          </>
        }
      />

      {createSeries.error && <ErrorAlert error={createSeries.error} />}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" isLoading={createSeries.isPending}>
          {createSeries.isPending ? messages.newSeries.submitting : messages.newSeries.submit}
        </Button>
      </div>
    </form>
  );
}

/** Edits the standards of an existing series; only changed fields are sent. */
export function SeriesStandardsForm({
  series,
  isLocked,
}: {
  series: SeriesRead;
  isLocked: boolean;
}) {
  const messages = useMessages();
  const updateSeries = useUpdateSeries(series.id);
  const creditCostUsd = useCreditCost();
  const form = useStandardsForm(valuesOf(series, creditCostUsd));
  const { dismissToast, showToast } = useToast();
  const changes = changedStandards(series, form.values, creditCostUsd);
  const hasChanges = Object.keys(changes).length > 0;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors = validateStandards(form.values, messages);
    form.setErrors(errors);
    dismissToast("series-settings-saved");
    if (Object.values(errors).some(Boolean) || !hasChanges) {
      return;
    }
    updateSeries.mutate(changes, {
      onSuccess: (result) => {
        form.setValues(valuesOf(result, creditCostUsd));
        showToast({
          id: "series-settings-saved",
          tone: "success",
          message: messages.settings.saved,
          duration: 0,
        });
      },
    });
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-5">
      <StandardsFields
        values={form.values}
        errors={form.errors}
        isLocked={isLocked}
        isDisabled={updateSeries.isPending}
        hasAutoClips
        onChange={(key, value) => {
          dismissToast("series-settings-saved");
          form.update(key, value);
        }}
      />
      {updateSeries.error && (
        <ErrorAlert error={updateSeries.error} onDismiss={() => updateSeries.reset()} />
      )}
      <div className="flex justify-end">
        <Button
          type="submit"
          variant="primary"
          isLoading={updateSeries.isPending}
          disabled={!hasChanges}
        >
          {updateSeries.isPending ? messages.settings.saving : messages.settings.save}
        </Button>
      </div>
    </form>
  );
}
