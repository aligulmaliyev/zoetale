import type { Locale } from "@/i18n/locales";
import { az } from "@/i18n/messages/az";
import { en, type Messages } from "@/i18n/messages/en";

export type { Messages };

const CATALOGUES: Record<Locale, Messages> = { en, az };

export function getMessages(locale: Locale): Messages {
  return CATALOGUES[locale];
}

/** The narration languages a project or series can be made in (not the interface languages). */
export const LANGUAGE_CODES = Object.keys(en.languages) as (keyof typeof en.languages)[];
