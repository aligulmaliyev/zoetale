"use client";

import { useId } from "react";

import { useCreditText } from "@/components/credits";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { InfoTip } from "@/components/ui/info-tip";
import { useVideoPricing } from "@/hooks/use-animation";
import { useMessages } from "@/i18n/locale-provider";
import type { AmbientMode, MouthMotion, VideoResolution } from "@/lib/api-client";
import { VIDEO_RESOLUTIONS, engineBlocker } from "@/lib/video";

const MOUTH_MOTIONS: readonly MouthMotion[] = ["closed", "talking"];
const AMBIENT_MODES: readonly AmbientMode[] = ["keep", "drop"];

const CHOICE_CLASSES =
  "flex cursor-pointer items-center gap-2 rounded-control border border-border px-3 py-3 text-sm has-checked:border-focus has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60";

export interface VideoSettingsValues {
  resolution: VideoResolution;
  mouthMotion: MouthMotion;
  ambientMode: AmbientMode;
}

interface VideoSettingsFieldsProps {
  values: VideoSettingsValues;
  isDisabled: boolean;
  onChange: <K extends keyof VideoSettingsValues>(key: K, value: VideoSettingsValues[K]) => void;
  /** Series only: the optional spending limit (typed text) and its error. */
  spendingLimit?: { value: string; error?: string; onChange: (value: string) => void };
}

/** The AI clip engine of this server (with its price per second, or why it cannot be used),
 * resolution, mouth motion, the default of the clips' own sound, and a limit. */
export function VideoSettingsFields({
  values,
  isDisabled,
  onChange,
  spendingLimit,
}: VideoSettingsFieldsProps) {
  const messages = useMessages();
  const name = useId();
  const pricing = useVideoPricing();
  const text = messages.videoSettings;

  const ai = pricing.data?.ai;
  const creditText = useCreditText();
  // Loading counts as having one, so the choice does not flash away.
  const hasSoundEngine = pricing.data === undefined || (pricing.data.ambience ?? null) !== null;
  const blocker = engineBlocker(pricing.data);
  let engineDetail: string = text.priceLoading;
  if (blocker !== null) {
    engineDetail = text.engineBlocked[blocker];
  } else if (ai?.basis === "free") {
    engineDetail = text.engineFree;
  } else if (ai !== undefined) {
    engineDetail = text.computePrice(creditText(ai.price_per_second_usd * 60));
  }
  const engineName =
    ai === undefined
      ? text.priceLoading
      : ai.provider === "placeholder"
        ? text.engines.placeholder
        : text.engines.runpod_wan;

  return (
    <fieldset className="flex flex-col gap-5" disabled={isDisabled}>
      <legend className="mb-1 text-base font-semibold">{text.legend}</legend>
      <div className="flex flex-col gap-2">
        <p className="flex items-center gap-1 text-sm font-medium">
          {text.engine}
          <InfoTip text={text.engineHint} />
        </p>
        <div className="flex flex-col rounded-control bg-surface-subtle px-3 py-3 text-sm sm:max-w-md">
          <span>{engineName}</span>
          <span className={blocker === null ? "text-xs text-muted" : "text-xs text-accent-strong"}>
            {engineDetail}
          </span>
        </div>
      </div>
      <fieldset className="flex min-w-0 flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">{text.resolution}</legend>
        <div className="grid grid-cols-2 gap-2 sm:max-w-md">
          {VIDEO_RESOLUTIONS.map((resolution) => (
            <label key={resolution} className={CHOICE_CLASSES}>
              <input
                type="radio"
                name={`${name}-resolution`}
                value={resolution}
                checked={values.resolution === resolution}
                onChange={() => onChange("resolution", resolution)}
                className="accent-accent"
              />
              <span className="flex flex-col">
                <span>{text.resolutions[resolution]}</span>
                <span className="text-xs text-muted">{text.resolutionSizes[resolution]}</span>
              </span>
            </label>
          ))}
        </div>
        <p className="text-xs text-muted">{text.resolutionHint}</p>
      </fieldset>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">{text.mouthMotion}</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {MOUTH_MOTIONS.map((motion) => (
            <label key={motion} className={CHOICE_CLASSES}>
              <input
                type="radio"
                name={`${name}-mouth`}
                value={motion}
                checked={values.mouthMotion === motion}
                onChange={() => onChange("mouthMotion", motion)}
                className="accent-accent"
              />
              {text.mouthMotions[motion]}
            </label>
          ))}
        </div>
        <p className="text-xs text-muted">{text.mouthLine}</p>
      </fieldset>

      {/* M36: with no clip sound engine only uploaded clips have a sound: one line instead. */}
      {!hasSoundEngine ? (
        <p className="text-xs text-muted">{messages.ambience.noEngineLine}</p>
      ) : (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-2 text-sm font-medium">{messages.ambience.settingLabel}</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {AMBIENT_MODES.map((mode) => (
              <label key={mode} className={CHOICE_CLASSES}>
                <input
                  type="radio"
                  name={`${name}-ambience`}
                  value={mode}
                  checked={values.ambientMode === mode}
                  onChange={() => onChange("ambientMode", mode)}
                  className="accent-accent"
                />
                {messages.ambience.settingOptions[mode]}
              </label>
            ))}
          </div>
          <p className="text-xs text-muted">{messages.ambience.settingHint}</p>
        </fieldset>
      )}

      {spendingLimit && (
        <Field label={text.spendingLimit} hint={text.spendingLimitHint} error={spendingLimit.error}>
          {(props) => (
            <input
              {...props}
              inputMode="numeric"
              value={spendingLimit.value}
              onChange={(event) => spendingLimit.onChange(event.target.value)}
              className={`${INPUT_CLASSES} sm:max-w-40`}
              autoComplete="off"
            />
          )}
        </Field>
      )}
    </fieldset>
  );
}
