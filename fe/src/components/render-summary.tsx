"use client";

import { useId, type ReactNode } from "react";

import { useMessages } from "@/i18n/locale-provider";
import type { CaptionStyle } from "@/lib/api-client";
import { formatDuration } from "@/lib/voiceover";

interface RenderSummaryProps {
  sceneCount: number;
  durationMs: number;
  aspectRatio: string;
  /** The clips' resolution: the video is rendered at it, never upscaled. */
  resolution: string;
  voiceLabel: string;
  burnSubtitles: boolean;
  /** null while the server's capabilities are loading. */
  canBurnSubtitles: boolean | null;
  isDisabled: boolean;
  onBurnSubtitlesChange: (value: boolean) => void;
  captionStyle?: CaptionStyle;
  onCaptionStyleChange?: (style: CaptionStyle) => void;
  /** The start / re-render button for the current state, if any. */
  action?: ReactNode;
}

export function RenderSummary({
  sceneCount,
  durationMs,
  aspectRatio,
  resolution,
  voiceLabel,
  burnSubtitles,
  canBurnSubtitles,
  isDisabled,
  onBurnSubtitlesChange,
  captionStyle = "plain",
  onCaptionStyleChange,
  action,
}: RenderSummaryProps) {
  const messages = useMessages();
  const checkboxId = useId();
  const hintId = useId();
  const labels = messages.render.summaryLabels;
  const isUnavailable = canBurnSubtitles === false;
  const hint =
    canBurnSubtitles === null
      ? messages.render.subtitlesChecking
      : isUnavailable
        ? messages.render.subtitlesUnavailable
        : messages.render.subtitlesHint;

  return (
    <section
      aria-labelledby="render-summary-heading"
      className="@container flex flex-col gap-4 border-y border-border py-5"
    >
      <h3 id="render-summary-heading" className="text-base font-semibold">
        {messages.render.summaryTitle}
      </h3>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm @xl:grid-cols-4">
        <SummaryItem label={labels.scenes} value={messages.render.sceneCount(sceneCount)} />
        <SummaryItem label={labels.duration} value={formatDuration(durationMs)} />
        <SummaryItem
          label={labels.aspectRatio}
          value={messages.render.aspectRatio(aspectRatio, resolution)}
        />
        <SummaryItem label={labels.voice} value={voiceLabel} />
      </dl>
      <div className="flex items-start gap-3">
        <input
          id={checkboxId}
          type="checkbox"
          checked={burnSubtitles && !isUnavailable}
          disabled={isDisabled || canBurnSubtitles !== true}
          aria-describedby={hintId}
          onChange={(event) => onBurnSubtitlesChange(event.target.checked)}
          className="mt-0.5 size-4 rounded-control border-border accent-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed"
        />
        <div className="min-w-0">
          <label
            htmlFor={checkboxId}
            className={`text-sm font-medium ${isUnavailable ? "text-muted" : ""}`}
          >
            {messages.render.subtitles}
          </label>
          <p
            id={hintId}
            className={`text-xs ${isUnavailable ? "text-accent-strong" : "text-muted"}`}
          >
            {hint}
          </p>
        </div>
      </div>
      {onCaptionStyleChange && burnSubtitles && canBurnSubtitles === true && (
        <fieldset className="flex flex-col gap-2" disabled={isDisabled}>
          <legend className="mb-2 text-sm font-medium">{messages.captionStyle.label}</legend>
          <div className="grid max-w-md grid-cols-2 gap-2">
            {(["plain", "highlight"] as const).map((style) => (
              <label
                key={style}
                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-control border border-border px-3 text-sm has-checked:border-foreground/60 has-checked:bg-surface-subtle has-focus-visible:outline-2 has-focus-visible:outline-focus has-disabled:cursor-not-allowed has-disabled:opacity-60"
              >
                <input
                  type="radio"
                  name={`caption-style-${checkboxId}`}
                  checked={captionStyle === style}
                  onChange={() => onCaptionStyleChange(style)}
                  className="size-4 accent-foreground"
                />
                {messages.captionStyle[style]}
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {action && <div className="flex flex-wrap gap-2">{action}</div>}
    </section>
  );
}

function SummaryItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="font-medium break-words">{value}</dd>
    </div>
  );
}
