/** The interface languages. Adding one: a code here, its name below, and its catalogue in
 * `messages/` (registered in `messages/index.ts`). */
export const LOCALES = ["en", "az"] as const;

export type Locale = (typeof LOCALES)[number];

export const DEFAULT_LOCALE: Locale = "en";

/** Each language in its own words, as the switcher shows it. */
export const LOCALE_NAMES: Record<Locale, string> = {
  en: "English",
  az: "Azərbaycanca",
};

/** The cookie that remembers the chosen language (read on the server, so the first paint
 * is already in it). */
export const LOCALE_COOKIE = "locale";

export const LOCALE_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 365;

/** The stored value as a supported locale; anything else is the default. */
export function toLocale(value: string | null | undefined): Locale {
  return LOCALES.find((locale) => locale === value) ?? DEFAULT_LOCALE;
}
