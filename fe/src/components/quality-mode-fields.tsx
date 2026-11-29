"use client";

import { useVideoPricing } from "@/hooks/use-animation";
import { useMessages } from "@/i18n/locale-provider";
import type { QualityMode } from "@/lib/api-client";

export interface QualityValues {
  qualityMode: QualityMode;
  imageCandidates: 1 | 2;
}

interface QualityModeFieldsProps {
  values: QualityValues;
  isDisabled: boolean;
  onChange: <K extends keyof QualityValues>(key: K, value: QualityValues[K]) => void;
}

/**
 * M33: quality mode (an automatic fix of an image with a major problem, a voice redone when
 * it drifts) and, with it, two candidates per image. The checks themselves always run.
 */
export function QualityModeFields({ values, isDisabled, onChange }: QualityModeFieldsProps) {
  const text = useMessages().qualityMode;
  const isOn = values.qualityMode === "on";
  // The worst case on a typical scene, worked out from the server's prices.
  const price = useVideoPricing().data?.quality ?? null;
  return (
    <fieldset className="flex flex-col gap-3" disabled={isDisabled}>
      <legend className="mb-1 text-base font-semibold">{text.legend}</legend>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={isOn}
          onChange={(event) => onChange("qualityMode", event.target.checked ? "on" : "off")}
          className="mt-0.5 size-4 accent-accent"
        />
        <span className="flex flex-col gap-0.5">
          <span className="font-medium">{text.label}</span>
          <span className="text-xs text-muted">{text.hint}</span>
          {price && (
            <span className="text-xs text-muted-strong">
              {price.is_free ? text.priceFree : text.price(price.extra_percent)}
            </span>
          )}
        </span>
      </label>
      {/* M36: two candidates exist only with quality mode on. */}
      {isOn && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={values.imageCandidates === 2}
            onChange={(event) => onChange("imageCandidates", event.target.checked ? 2 : 1)}
            className="mt-0.5 size-4 accent-accent"
          />
          <span className="flex flex-col gap-0.5">
            <span className="font-medium">{text.candidatesLabel}</span>
            <span className="text-xs text-muted">{text.candidatesHint}</span>
            {price && !price.is_free && (
              <span className="text-xs text-muted-strong">
                {text.candidatesPrice(price.extra_with_candidates_percent)}
              </span>
            )}
          </span>
        </label>
      )}
    </fieldset>
  );
}
