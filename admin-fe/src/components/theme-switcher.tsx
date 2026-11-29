"use client";

import { useTheme } from "@/components/theme-provider";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { THEMES, type Theme } from "@/lib/theme";

const THEME_ICONS: Record<Theme, IconName> = {
  dark: "moon",
  light: "sun",
  system: "monitor",
};

/** One button per colour theme; the current one is pressed. */
export function ThemeSwitcher({ className = "" }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  const messages = useMessages();
  return (
    <div
      role="group"
      aria-label={messages.theme.label}
      className={`inline-flex shrink-0 rounded-control border border-border p-0.5 ${className}`}
    >
      {THEMES.map((option) => {
        const isCurrent = option === theme;
        return (
          <button
            key={option}
            type="button"
            aria-pressed={isCurrent}
            aria-label={messages.theme[option]}
            title={messages.theme[option]}
            onClick={() => setTheme(option)}
            className={`flex size-7 items-center justify-center rounded-[4px] ${FOCUS_RING} ${
              isCurrent
                ? "bg-surface-raised text-foreground"
                : "text-muted hover:bg-surface-subtle hover:text-foreground"
            }`}
          >
            <Icon name={THEME_ICONS[option]} className="size-3.5" />
          </button>
        );
      })}
    </div>
  );
}
