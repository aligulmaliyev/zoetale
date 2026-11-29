import type { Locale } from "@/i18n/locales";

/**
 * M42: credits beside dollars (the studio's own conversion, copied): customers see credits,
 * admins see both. `ceil(usd / CREDIT_COST_USD)`, like the server. Pure.
 */

/** The server's default `CREDIT_COST_USD`, used until the overview has loaded. */
export const DEFAULT_CREDIT_COST_USD = 0.004;

/** Whole credits for a dollar amount, rounded up; a tiny float error never adds a credit. */
export function toCredits(usd: number, creditCostUsd: number = DEFAULT_CREDIT_COST_USD): number {
  if (!(usd > 0) || !(creditCostUsd > 0)) {
    return 0;
  }
  return Math.ceil(usd / creditCostUsd - 1e-9);
}

const GROUP_SEPARATOR: Record<Locale, string> = { en: ",", az: "." };

/** "1,240" in English, "1.240" in Azerbaijani. */
export function formatCredits(credits: number, locale: Locale): string {
  const sign = credits < 0 ? "-" : "";
  const digits = String(Math.abs(Math.round(credits)));
  return `${sign}${digits.replace(/\B(?=(\d{3})+(?!\d))/g, GROUP_SEPARATOR[locale])}`;
}
