import type { Locale } from "@/i18n/locales";

/**
 * M42: the studio shows credits, never dollars. The API keeps its USD fields (the
 * paid-request handshake compares exact dollars); every amount shown is turned into credits
 * here, rounded up like the server (`ceil(usd / CREDIT_COST_USD)`). Pure.
 */

/** The server's default `CREDIT_COST_USD`, used until `GET /billing/catalog` has loaded. */
export const DEFAULT_CREDIT_COST_USD = 0.004;

/** Whole credits for a dollar amount, rounded up; a tiny float error never adds a credit. */
export function toCredits(usd: number, creditCostUsd: number = DEFAULT_CREDIT_COST_USD): number {
  if (!(usd > 0) || !(creditCostUsd > 0)) {
    return 0;
  }
  return Math.ceil(usd / creditCostUsd - 1e-9);
}

/** Dollars for whole credits (a series' spending limit is stored in dollars). */
export function creditsToUsd(
  credits: number,
  creditCostUsd: number = DEFAULT_CREDIT_COST_USD,
): number {
  return Math.round(credits * creditCostUsd * 10_000) / 10_000;
}

const GROUP_SEPARATOR: Record<Locale, string> = { en: ",", az: "." };

/** "1,240" in English, "1.240" in Azerbaijani (CLDR), without relying on the browser's ICU. */
export function formatCredits(credits: number, locale: Locale): string {
  const sign = credits < 0 ? "-" : "";
  const digits = String(Math.abs(Math.round(credits)));
  const grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, GROUP_SEPARATOR[locale]);
  return `${sign}${grouped}`;
}

/** About how many minutes of finished video a balance makes (`CREDITS_PER_VIDEO_MINUTE`). */
export function videoMinutes(credits: number, creditsPerVideoMinute: number): number {
  if (!(creditsPerVideoMinute > 0) || credits <= 0) {
    return 0;
  }
  return Math.floor(credits / creditsPerVideoMinute);
}

/** The sentinel a message function is given in place of an amount, so the amount can be
 * drawn as icon + number in the middle of any translated sentence. */
export const AMOUNT_SENTINEL = "\u0000amount\u0000";

/** A translated sentence split around its amount: `[before, after]`, or null without one. */
export function splitAroundAmount(text: string): [string, string] | null {
  const index = text.indexOf(AMOUNT_SENTINEL);
  if (index < 0) {
    return null;
  }
  return [text.slice(0, index), text.slice(index + AMOUNT_SENTINEL.length)];
}
