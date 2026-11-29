"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { AdvancedSettings } from "@/components/advanced-settings";
import { NarrationCastPicker, useLibraryCharacters } from "@/components/narration-cast";
import { SpeechPaceChoice } from "@/components/speech-pace-choice";
import { MAX_NARRATION_STYLE_LENGTH } from "@/components/narration-style-editor";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { KitTextField } from "@/components/kit-text-field";
import { QualityModeFields, type QualityValues } from "@/components/quality-mode-fields";
import { VideoSettingsFields, type VideoSettingsValues } from "@/components/video-settings-fields";
import { StylePresetChips } from "@/components/style-preset-chips";
import { TtsProviderChoice } from "@/components/tts-provider-choice";
import { VoiceGallery } from "@/components/voice-gallery";
import { useDefaultLanguage } from "@/hooks/use-last-language";
import { useCreateProject, useTtsProviders, useVoices } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import { LANGUAGE_CODES, type Messages } from "@/i18n/messages";
import type { ProjectCreate, ProjectRead, SpeechPace, TtsProviderName } from "@/lib/api-client";
import { narrationCastIssue } from "@/lib/characters";
import { rememberLanguage } from "@/lib/last-language";
import {
  GEMINI_TTS,
  choosableProviders,
  isTtsAvailable,
  ttsUnavailableReason,
} from "@/lib/tts-providers";
import { routes } from "@/lib/routes";

const MIN_DURATION_SECONDS = 10;
const MAX_DURATION_SECONDS = 600;
const MAX_TITLE_LENGTH = 200;
const MAX_TEXT_LENGTH = 2000;

type AspectRatio = ProjectCreate["aspect_ratio"];
const ASPECT_RATIOS: AspectRatio[] = ["16:9", "9:16"];

interface ProjectFormValues {
  title: string;
  topic: string;
  language: string;
  voiceName: string;
  narrationStyle: string;
  speechPace: SpeechPace;
  aspectRatio: AspectRatio;
  targetDuration: string;
  stylePrompt: string;
}

type FormErrors = Partial<Record<keyof ProjectFormValues, string>>;

function validateProjectForm(values: ProjectFormValues, messages: Messages): FormErrors {
  const errors: FormErrors = {};
  const text = messages.newProject.validation;
  const title = values.title.trim();
  if (title === "") {
    errors.title = text.titleRequired;
  } else if (title.length > MAX_TITLE_LENGTH) {
    errors.title = text.titleTooLong;
  }
  const topic = values.topic.trim();
  if (topic === "") {
    errors.topic = text.topicRequired;
  } else if (topic.length > MAX_TEXT_LENGTH) {
    errors.topic = text.topicTooLong;
  }
  if (values.voiceName === "") {
    errors.voiceName = text.voiceRequired;
  }
  const duration = Number(values.targetDuration);
  if (
    !/^\d+$/.test(values.targetDuration.trim()) ||
    duration < MIN_DURATION_SECONDS ||
    duration > MAX_DURATION_SECONDS
  ) {
    errors.targetDuration = text.durationRange(MIN_DURATION_SECONDS, MAX_DURATION_SECONDS);
  }
  if (values.stylePrompt.length > MAX_TEXT_LENGTH) {
    errors.stylePrompt = text.styleTooLong;
  }
  if (values.narrationStyle.trim().length > MAX_NARRATION_STYLE_LENGTH) {
    errors.narrationStyle = text.narrationStyleTooLong(MAX_NARRATION_STYLE_LENGTH);
  }
  return errors;
}

/** A narration project's settings as the form's starting values (title and topic stay new). */
function valuesFrom(template: ProjectRead | null): ProjectFormValues {
  return {
    title: "",
    topic: "",
    // M36: "" until chosen: the form then starts in the last language used (or the interface's).
    language: template?.language ?? "",
    voiceName: template?.voice_name ?? "",
    narrationStyle: template?.narration_style ?? "",
    speechPace: template?.speech_pace ?? "normal",
    aspectRatio: template?.aspect_ratio === "9:16" ? "9:16" : "16:9",
    targetDuration: String(template?.target_duration_seconds ?? 60),
    stylePrompt: template?.style_prompt ?? "",
  };
}

/** `template`: start from another narration project's settings ("New with these settings"). */
export function NewProjectForm({ template = null }: { template?: ProjectRead | null }) {
  const messages = useMessages();
  const router = useRouter();
  const createProject = useCreateProject();
  const [chosenValues, setValues] = useState<ProjectFormValues>(() => valuesFrom(template));
  const defaultLanguage = useDefaultLanguage();
  const values: ProjectFormValues = {
    ...chosenValues,
    language: chosenValues.language || defaultLanguage,
  };
  const [errors, setErrors] = useState<FormErrors>({});
  // Narration has one voice and no characters: mouths stay closed unless chosen.
  const [video, setVideo] = useState<VideoSettingsValues>({
    resolution: template?.video_resolution ?? "720p",
    mouthMotion: template?.mouth_motion ?? "closed",
    // Narration sounds as before M19 unless the clip's ambience is kept.
    ambientMode: template?.ambient_mode ?? "drop",
  });
  const [quality, setQuality] = useState<QualityValues>({
    qualityMode: template?.quality_mode ?? "off",
    imageCandidates: template?.image_candidates === 2 ? 2 : 1,
  });
  const [allowKitText, setAllowKitText] = useState(template?.allow_kit_text ?? false);
  // M34: library characters this video may show (a copied project starts with its cast).
  const library = useLibraryCharacters();
  const [characterIds, setCharacterIds] = useState<string[]>(
    () => template?.library_cast.map((character) => character.id) ?? [],
  );
  // Only characters the library still offers, ready to join.
  const castIds = characterIds.filter((id) =>
    library.characters.some(
      (character) => character.id === id && narrationCastIssue(character) === null,
    ),
  );
  const providers = useTtsProviders();
  // M28: a copied project keeps its provider while it can still be used.
  const [selectedProvider, setSelectedProvider] = useState<TtsProviderName>(
    template?.tts_provider ?? GEMINI_TTS,
  );
  const providerChoices = choosableProviders(providers.data, GEMINI_TTS);
  const provider = providerChoices.includes(selectedProvider) ? selectedProvider : GEMINI_TTS;
  const voices = useVoices(provider, values.language, {
    // If the provider list failed to load, try the voices anyway (the server answers 409).
    enabled: providers.isError || isTtsAvailable(providers.data, provider),
  });

  // The chosen voice stays only while the list offers it; else the first one.
  const voiceList = voices.data ?? [];
  const voiceName = voiceList.some((voice) => voice.short_name === values.voiceName)
    ? values.voiceName
    : (voiceList[0]?.short_name ?? "");

  function update<K extends keyof ProjectFormValues>(key: K, value: ProjectFormValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
    setErrors((current) => ({ ...current, [key]: undefined }));
  }

  /** M37: one character cast: its voice becomes the narrator's, when the list offers it. */
  function handleCastChange(next: string[]) {
    setCharacterIds(next);
    if (next.length !== 1 || castIds.length === 1) {
      return;
    }
    const member = library.characters.find((character) => character.id === next[0]);
    if (member && voiceList.some((voice) => voice.short_name === member.voice_name)) {
      update("voiceName", member.voice_name);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitted = { ...values, voiceName };
    const nextErrors = validateProjectForm(submitted, messages);
    setErrors(nextErrors);
    if (Object.values(nextErrors).some(Boolean)) {
      return;
    }
    createProject.mutate(
      {
        title: submitted.title.trim(),
        topic: submitted.topic.trim(),
        language: submitted.language,
        tts_provider: provider,
        voice_name: submitted.voiceName,
        narration_style: submitted.narrationStyle.trim(),
        speech_pace: submitted.speechPace,
        aspect_ratio: submitted.aspectRatio,
        target_duration_seconds: Number(submitted.targetDuration),
        style_prompt: submitted.stylePrompt.trim(),
        video_resolution: video.resolution,
        mouth_motion: video.mouthMotion,
        ambient_mode: video.ambientMode,
        quality_mode: quality.qualityMode,
        image_candidates: quality.imageCandidates,
        allow_kit_text: allowKitText,
        character_ids: castIds,
      },
      {
        onSuccess: (project) => {
          rememberLanguage(submitted.language);
          router.push(routes.project(project.id).script);
        },
      },
    );
  }

  const fields = messages.newProject.fields;
  let voiceHint: string | null = null;
  if (providers.isPending || voices.isLoading) {
    voiceHint = messages.newProject.voicesLoading;
  } else if (providers.isError) {
    voiceHint = messages.newProject.providersError;
  } else if (ttsUnavailableReason(providers.data, messages, provider) !== null) {
    voiceHint = ttsUnavailableReason(providers.data, messages, provider);
  } else if (voices.isError) {
    voiceHint = messages.newProject.voicesError;
  } else if (voiceList.length === 0) {
    voiceHint = messages.newProject.voicesEmpty;
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-6">
      {/* M36: the essentials first; everything most videos never change under "Advanced". */}
      <Field label={fields.title} error={errors.title}>
        {(props) => (
          <input
            {...props}
            value={values.title}
            onChange={(event) => update("title", event.target.value)}
            className={INPUT_CLASSES}
            autoComplete="off"
          />
        )}
      </Field>

      <Field label={fields.topic} hint={fields.topicHint} error={errors.topic}>
        {(props) => (
          <textarea
            {...props}
            value={values.topic}
            onChange={(event) => update("topic", event.target.value)}
            rows={3}
            className={`${TEXTAREA_CLASSES} min-h-20`}
          />
        )}
      </Field>

      <div className="grid gap-5 sm:grid-cols-3 sm:items-start">
        <Field label={fields.language}>
          {(props) => (
            <select
              {...props}
              value={values.language}
              onChange={(event) => update("language", event.target.value)}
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

        <fieldset className="flex min-w-0 flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">{fields.aspectRatio}</legend>
          <div className="grid grid-cols-2 gap-2">
            {ASPECT_RATIOS.map((ratio) => (
              <label
                key={ratio}
                className="flex min-h-control-lg cursor-pointer items-center gap-2 rounded-control border border-border px-3 py-2 text-sm has-checked:border-focus has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus"
              >
                <input
                  type="radio"
                  name="aspect_ratio"
                  value={ratio}
                  checked={values.aspectRatio === ratio}
                  onChange={() => update("aspectRatio", ratio)}
                  className="accent-accent"
                />
                <span className="min-w-0 break-words">
                  {messages.newProject.aspectRatios[ratio]}
                </span>
              </label>
            ))}
          </div>
        </fieldset>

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
              onChange={(event) => update("targetDuration", event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      </div>

      <div className="flex flex-col gap-3">
        <Field label={fields.stylePrompt} hint={fields.stylePromptHint} error={errors.stylePrompt}>
          {(props) => (
            <textarea
              {...props}
              value={values.stylePrompt}
              onChange={(event) => update("stylePrompt", event.target.value)}
              rows={2}
              className={`${TEXTAREA_CLASSES} min-h-16`}
            />
          )}
        </Field>
        <StylePresetChips
          value={values.stylePrompt}
          onPick={(stylePrompt) => update("stylePrompt", stylePrompt)}
        />
      </div>

      <VoiceGallery
        voices={voiceList}
        value={voiceName}
        language={values.language}
        label={fields.voice}
        onChange={(name) => update("voiceName", name)}
        hints={voiceHint ? [voiceHint] : []}
        error={errors.voiceName}
        provider={provider}
        isCompact
      />

      <NarrationCastPicker
        characters={library.characters}
        isPending={library.isPending}
        value={castIds}
        isDisabled={createProject.isPending}
        onChange={handleCastChange}
      />

      <AdvancedSettings hint={messages.advancedSettings.projectHint}>
        <TtsProviderChoice
          choices={providerChoices}
          value={provider}
          onChange={setSelectedProvider}
        />

        <SpeechPaceChoice
          value={values.speechPace}
          onChange={(pace) => update("speechPace", pace)}
          isDisabled={createProject.isPending}
          hint={messages.speechPace.newHint}
        />

        <Field
          label={fields.narrationStyle}
          hint={fields.narrationStyleHint}
          error={errors.narrationStyle}
        >
          {(props) => (
            <textarea
              {...props}
              value={values.narrationStyle}
              onChange={(event) => update("narrationStyle", event.target.value)}
              rows={2}
              className={`${TEXTAREA_CLASSES} min-h-16`}
            />
          )}
        </Field>

        <VideoSettingsFields
          values={video}
          isDisabled={createProject.isPending}
          onChange={(key, value) => setVideo((current) => ({ ...current, [key]: value }))}
        />

        <QualityModeFields
          values={quality}
          isDisabled={createProject.isPending}
          onChange={(key, value) => setQuality((current) => ({ ...current, [key]: value }))}
        />

        <KitTextField
          checked={allowKitText}
          isDisabled={createProject.isPending}
          onChange={setAllowKitText}
        />
      </AdvancedSettings>

      {createProject.error && <ErrorAlert error={createProject.error} />}

      <div className="flex justify-end">
        <Button type="submit" variant="primary" isLoading={createProject.isPending}>
          {createProject.isPending ? messages.newProject.submitting : messages.newProject.submit}
        </Button>
      </div>
    </form>
  );
}
