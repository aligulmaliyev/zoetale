"use client";

import { FOCUS_RING } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import { STYLE_PRESET_IDS, STYLE_PRESETS, presetOf } from "@/lib/style-presets";

interface StylePresetChipsProps {
  value: string;
  onPick: (stylePrompt: string) => void;
  isDisabled?: boolean;
}

/** One click fills the style field with a ready-made style; the field stays editable. */
export function StylePresetChips({ value, onPick, isDisabled = false }: StylePresetChipsProps) {
  const messages = useMessages();
  const text = messages.stylePresets;
  const active = presetOf(value);
  return (
    <div role="group" aria-label={text.label} className="flex flex-wrap items-center gap-2">
      <span className="slate mr-1 text-muted">{text.label}</span>
      {STYLE_PRESET_IDS.map((id) => (
        <button
          key={id}
          type="button"
          disabled={isDisabled}
          aria-pressed={active === id}
          onClick={() => onPick(STYLE_PRESETS[id])}
          className={`min-h-8 rounded-pill border px-3 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60 motion-reduce:transition-none ${FOCUS_RING} ${
            active === id
              ? "border-foreground bg-surface-subtle text-foreground"
              : "border-border-strong/60 text-muted-strong hover:border-border-strong hover:text-foreground"
          }`}
        >
          {text.presets[id]}
        </button>
      ))}
    </div>
  );
}
