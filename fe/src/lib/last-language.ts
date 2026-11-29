import { LANGUAGE_CODES } from "@/i18n/messages";
import type { Locale } from "@/i18n/locales";

/** M36: the language a new project or series starts in, kept in this browser. */
export const LAST_LANGUAGE_KEY = "last-language";

const LOCALE_LANGUAGES: Record<Locale, string> = { en: "en-US", az: "az-AZ" };

function isLanguageCode(value: string | null): value is string {
  return value !== null && (LANGUAGE_CODES as readonly string[]).includes(value);
}

/** The last language used when it is still offered, otherwise the interface language. */
export function defaultLanguage(stored: string | null, locale: Locale): string {
  return isLanguageCode(stored) ? stored : LOCALE_LANGUAGES[locale];
}

export function readLastLanguage(): string | null {
  try {
    return window.localStorage.getItem(LAST_LANGUAGE_KEY);
  } catch {
    return null;
  }
}

export function rememberLanguage(language: string): void {
  try {
    window.localStorage.setItem(LAST_LANGUAGE_KEY, language);
  } catch {
    // Storage can be blocked (private windows): the next form starts in the interface language.
  }
}
