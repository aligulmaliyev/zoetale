"use client";

import { useSyncExternalStore } from "react";

import { useLocale } from "@/i18n/locale-provider";
import { defaultLanguage, readLastLanguage } from "@/lib/last-language";

const subscribe = () => () => {};

/**
 * M36: the language a new form starts in: the last one used in this browser, otherwise the
 * interface language (the server renders the interface language).
 */
export function useDefaultLanguage(): string {
  const { locale } = useLocale();
  return useSyncExternalStore(
    subscribe,
    () => defaultLanguage(readLastLanguage(), locale),
    () => defaultLanguage(null, locale),
  );
}
