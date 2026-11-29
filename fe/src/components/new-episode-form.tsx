"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { BackLink } from "@/components/back-link";
import { CastPicker } from "@/components/cast-picker";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { StageLoadError } from "@/components/stage-layout";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useCreateEpisode, useSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { EpisodeCreate, SeriesRead } from "@/lib/api-client";
import { routes } from "@/lib/routes";

const MIN_DURATION_SECONDS = 10;
const MAX_DURATION_SECONDS = 600;

type Choice = "default" | "on" | "off";

interface EpisodeValues {
  title: string;
  synopsis: string;
  castIds: string[];
  /** Empty: the series default. */
  targetDuration: string;
  subtitles: Choice;
}

type EpisodeErrors = Partial<Record<"title" | "synopsis" | "castIds" | "targetDuration", string>>;

export function validateEpisode(values: EpisodeValues, messages: Messages): EpisodeErrors {
  const text = messages.newEpisode.validation;
  const errors: EpisodeErrors = {};
  if (values.title.trim() === "") {
    errors.title = text.titleRequired;
  }
  if (values.synopsis.trim() === "") {
    errors.synopsis = text.synopsisRequired;
  }
  const duration = values.targetDuration.trim();
  if (
    duration !== "" &&
    (!/^\d+$/.test(duration) ||
      Number(duration) < MIN_DURATION_SECONDS ||
      Number(duration) > MAX_DURATION_SECONDS)
  ) {
    errors.targetDuration = messages.seriesFields.validation.durationRange(
      MIN_DURATION_SECONDS,
      MAX_DURATION_SECONDS,
    );
  }
  return errors;
}

export function toEpisodeCreate(values: EpisodeValues): EpisodeCreate {
  const duration = values.targetDuration.trim();
  return {
    title: values.title.trim(),
    topic: values.synopsis.trim(),
    character_ids: values.castIds,
    target_duration_seconds: duration === "" ? null : Number(duration),
    is_subtitles_enabled: values.subtitles === "default" ? null : values.subtitles === "on",
  };
}

export function NewEpisodeForm({ seriesId }: { seriesId: string }) {
  const messages = useMessages();
  const series = useSeries(seriesId);
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5">
      <BackLink href={routes.series(seriesId).episodes} label={messages.newEpisode.back} />
      <div>
        <h2 className="font-display text-xl font-semibold tracking-tight">
          {messages.newEpisode.title}
        </h2>
        <p className="mt-1 text-sm text-muted-strong">{messages.newEpisode.intro}</p>
      </div>
      {series.isPending ? (
        <div
          aria-hidden="true"
          className="h-96 animate-pulse border-y border-border bg-surface-subtle"
        />
      ) : series.error ? (
        <StageLoadError error={series.error} onRetry={() => void series.refetch()} />
      ) : (
        <EpisodeForm series={series.data} />
      )}
    </div>
  );
}

function EpisodeForm({ series }: { series: SeriesRead }) {
  const messages = useMessages();
  const router = useRouter();
  const createEpisode = useCreateEpisode(series.id);
  const [values, setValues] = useState<EpisodeValues>({
    title: "",
    synopsis: "",
    castIds: [],
    targetDuration: "",
    subtitles: "default",
  });
  const [errors, setErrors] = useState<EpisodeErrors>({});
  const fields = messages.newEpisode.fields;

  function update<K extends keyof EpisodeValues>(key: K, value: EpisodeValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
    setErrors((current) => ({ ...current, [key]: undefined }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validateEpisode(values, messages);
    setErrors(nextErrors);
    if (Object.values(nextErrors).some(Boolean)) {
      return;
    }
    createEpisode.mutate(toEpisodeCreate(values), {
      onSuccess: (project) => router.push(routes.project(project.id).script),
    });
  }

  const defaultDuration = messages.newEpisode.seconds(series.target_episode_duration_seconds);
  const defaultSubtitles = series.is_subtitles_enabled ? fields.on : fields.off;

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-8">
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(20rem,0.85fr)]">
        <div className="flex flex-col gap-5">
          <Field label={fields.title} error={errors.title}>
            {(props) => (
              <input
                {...props}
                value={values.title}
                onChange={(event) => update("title", event.target.value)}
                maxLength={200}
                className={INPUT_CLASSES}
                autoComplete="off"
              />
            )}
          </Field>
          <Field label={fields.synopsis} hint={fields.synopsisHint} error={errors.synopsis}>
            {(props) => (
              <textarea
                {...props}
                value={values.synopsis}
                onChange={(event) => update("synopsis", event.target.value)}
                maxLength={2000}
                rows={3}
                className={`${TEXTAREA_CLASSES} min-h-20`}
              />
            )}
          </Field>
        </div>

        <div className="border-t border-border pt-6 lg:border-t-0 lg:border-l lg:pt-0 lg:pl-8">
          <CastPicker
            characters={series.characters}
            selectedIds={values.castIds}
            onChange={(ids) => update("castIds", ids)}
            isDisabled={createEpisode.isPending}
            error={errors.castIds}
          />
        </div>
      </div>

      <div className="grid gap-5 border-t border-border pt-6 sm:grid-cols-2 sm:items-start">
        <Field
          label={fields.targetDuration}
          hint={fields.seriesDefault(defaultDuration)}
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
              placeholder={String(series.target_episode_duration_seconds)}
              value={values.targetDuration}
              onChange={(event) => update("targetDuration", event.target.value)}
              className={`${INPUT_CLASSES} sm:max-w-40`}
            />
          )}
        </Field>
        <Field label={fields.subtitles}>
          {(props) => (
            <select
              {...props}
              value={values.subtitles}
              onChange={(event) => update("subtitles", event.target.value as Choice)}
              className={INPUT_CLASSES}
            >
              <option value="default">{fields.seriesDefault(defaultSubtitles)}</option>
              <option value="on">{fields.on}</option>
              <option value="off">{fields.off}</option>
            </select>
          )}
        </Field>
      </div>

      {createEpisode.error && <ErrorAlert error={createEpisode.error} />}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" isLoading={createEpisode.isPending}>
          {createEpisode.isPending ? messages.newEpisode.submitting : messages.newEpisode.submit}
        </Button>
      </div>
    </form>
  );
}
