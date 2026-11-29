"use client";

import { FOCUS_RING } from "@/components/ui/button";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { LOCALE_NAMES, LOCALES } from "@/i18n/locales";

/** One button per interface language; the current one is pressed. */
export function LanguageSwitcher({ className = "" }: { className?: string }) {
  const { locale, setLocale } = useLocale();
  const messages = useMessages();
  return (
    <div
      role="group"
      aria-label={messages.locale.label}
      className={`inline-flex shrink-0 rounded-control border border-border p-0.5 ${className}`}
    >
      {LOCALES.map((code) => {
        const isCurrent = code === locale;
        return (
          <button
            key={code}
            type="button"
            lang={code}
            aria-pressed={isCurrent}
            // The visible code starts the name (WCAG 2.5.3, label in name).
            aria-label={`${code} · ${LOCALE_NAMES[code]}`}
            title={LOCALE_NAMES[code]}
            onClick={() => setLocale(code)}
            className={`min-h-6 rounded-[4px] px-2 text-xs font-medium ${FOCUS_RING} ${
              isCurrent
                ? "bg-surface-raised text-foreground"
                : "text-muted hover:bg-surface-subtle hover:text-foreground"
            }`}
          >
            {code}
          </button>
        );
      })}
    </div>
  );
}
