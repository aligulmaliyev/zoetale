/**
 * The catalog editor's pure helpers: a plan's entitlements as typed fields (and back), minutes
 * of finished video for a number of credits, and the estimated margin of a price or pack.
 */

import type { Locale } from "@/i18n/locales";
import { formatKeyValueLines, parseKeyValueLines } from "@/lib/ops";

/** Every entitlement the editor has a field for (the backend's `EntitlementKey`). */
export const KNOWN_ENTITLEMENTS = [
  "monthly_credits",
  "one_time_credits",
  "storage_quota_bytes",
  "job_concurrency",
  "video_concurrency",
  "max_render_resolution",
  "end_card",
  "priority",
] as const;
export type KnownEntitlement = (typeof KNOWN_ENTITLEMENTS)[number];

/** The whole-number fields, in the order the editor shows them (storage is in GB). */
export const COUNT_ENTITLEMENTS = [
  "monthly_credits",
  "one_time_credits",
  "job_concurrency",
  "video_concurrency",
  "priority",
] as const;
export type CountEntitlement = (typeof COUNT_ENTITLEMENTS)[number];

export const RENDER_RESOLUTIONS = ["720p", "1080p"] as const;
export type RenderResolution = (typeof RENDER_RESOLUTIONS)[number];

/** Storage quotas are stored in bytes and seeded in whole GiB, shown as "GB". */
export const BYTES_PER_GB = 1024 ** 3;

/** Paddle's fee per payment (5% + $0.50), used only for the margin estimate. */
export const PADDLE_FEE_SHARE = 0.05;
export const PADDLE_FEE_FIXED_USD = 0.5;
/** Paddle charges more below this amount, so such prices get a warning. */
export const SMALL_AMOUNT_USD = 10;
/** A margin below this share gets a warning. */
export const LOW_MARGIN_SHARE = 0.5;

export interface EntitlementDraft {
  counts: Record<CountEntitlement, string>;
  storageGb: string;
  /** "" follows the Free plan (or, for the Free plan, the server default). */
  maxRenderResolution: "" | RenderResolution;
  isEndCard: boolean;
  /** key=value lines of the entitlements without a field. */
  advanced: string;
}

function countText(value: unknown): string {
  return typeof value === "number" ? String(value) : "";
}

/** GB with at most two decimals, without trailing zeros ("15", "1.5"). */
export function formatGb(bytes: number): string {
  return String(Math.round((bytes / BYTES_PER_GB) * 100) / 100);
}

/**
 * The form's starting values. A missing end card follows what the plan gets today: the Free
 * plan's value for another plan (`freeEndCard`), off otherwise.
 */
export function entitlementDraft(
  values: Record<string, unknown>,
  freeEndCard: boolean,
): EntitlementDraft {
  const known = new Set<string>(KNOWN_ENTITLEMENTS);
  const unknown = Object.fromEntries(Object.entries(values).filter(([key]) => !known.has(key)));
  const storage = values.storage_quota_bytes;
  const resolution = values.max_render_resolution;
  return {
    counts: Object.fromEntries(
      COUNT_ENTITLEMENTS.map((key) => [key, countText(values[key])]),
    ) as Record<CountEntitlement, string>,
    storageGb: typeof storage === "number" ? formatGb(storage) : "",
    maxRenderResolution: resolution === "720p" || resolution === "1080p" ? resolution : "",
    isEndCard: typeof values.end_card === "boolean" ? values.end_card : freeEndCard,
    advanced: formatKeyValueLines(unknown),
  };
}

export type DraftProblem =
  | { field: CountEntitlement | "storageGb"; kind: "invalid" }
  | { field: "advanced"; kind: "invalid" }
  | { field: "advanced"; kind: "known"; key: string };

const WHOLE_NUMBER = /^\d+$/;
const DECIMAL = /^\d+(\.\d{1,2})?$/;

/** A typed decimal with "." or "," (Azerbaijani writes "1,5"), or null. */
function decimalText(text: string): string | null {
  const value = text.trim().replace(",", ".");
  return DECIMAL.test(value) ? value : null;
}

/**
 * Every entitlement the plan saves (the server replaces them all: an empty field leaves the
 * key out, so the plan follows the Free plan or the server default), or the problems found.
 */
export function entitlementValues(
  draft: EntitlementDraft,
): { values: Record<string, unknown> } | { problems: DraftProblem[] } {
  const problems: DraftProblem[] = [];
  const values: Record<string, unknown> = {};
  for (const key of COUNT_ENTITLEMENTS) {
    const text = draft.counts[key].trim();
    if (text === "") continue;
    if (!WHOLE_NUMBER.test(text) || !Number.isSafeInteger(Number(text))) {
      problems.push({ field: key, kind: "invalid" });
    } else {
      values[key] = Number(text);
    }
  }
  if (draft.storageGb.trim() !== "") {
    const gb = decimalText(draft.storageGb);
    if (gb !== null) values.storage_quota_bytes = Math.round(Number(gb) * BYTES_PER_GB);
    else problems.push({ field: "storageGb", kind: "invalid" });
  }
  if (draft.maxRenderResolution !== "") values.max_render_resolution = draft.maxRenderResolution;
  values.end_card = draft.isEndCard;
  const advanced = parseKeyValueLines(draft.advanced);
  if (advanced === null) {
    problems.push({ field: "advanced", kind: "invalid" });
  } else {
    const known = new Set<string>(KNOWN_ENTITLEMENTS);
    for (const [key, value] of Object.entries(advanced)) {
      if (known.has(key)) problems.push({ field: "advanced", kind: "known", key });
      else values[key] = value;
    }
  }
  return problems.length > 0 ? { problems } : { values };
}

/** Minutes of finished video a number of credits makes, about: one decimal under 10. */
export function videoMinutes(credits: number, creditsPerMinute: number): number {
  if (!(credits > 0) || !(creditsPerMinute > 0)) return 0;
  const minutes = credits / creditsPerMinute;
  return minutes < 10 ? Math.round(minutes * 10) / 10 : Math.round(minutes);
}

/** "2.4" in English, "2,4" in Azerbaijani. */
export function formatDecimal(value: number, locale: Locale): string {
  const text = String(value);
  return locale === "az" ? text.replace(".", ",") : text;
}

/** A plan's monthly credits: its own value, else the Free plan's, else none. */
export function monthlyCredits(
  values: Record<string, unknown>,
  free: Record<string, unknown> | undefined,
): number {
  const own = values.monthly_credits;
  if (typeof own === "number") return own;
  const inherited = free?.monthly_credits;
  return typeof inherited === "number" ? inherited : 0;
}

/** The credits one payment of a price buys at full use: a year's price buys 12 months. */
export function creditsPerPayment(monthly: number, interval: "month" | "year"): number {
  return interval === "year" ? monthly * 12 : monthly;
}

export interface MarginEstimate {
  /** The share of the amount left (can be negative); null for an amount of 0. */
  share: number | null;
  feeUsd: number;
  creditsUsd: number;
  isLow: boolean;
  isSmallAmount: boolean;
}

/**
 * Pure: (amount − Paddle's fee − credits × the credit's cost) ÷ amount, with every credit used.
 * An estimate: taxes, refunds, and Paddle's fee below $10 are not modelled.
 */
export function estimateMargin(
  amountUsd: number,
  credits: number,
  creditCostUsd: number,
): MarginEstimate {
  const feeUsd = amountUsd > 0 ? amountUsd * PADDLE_FEE_SHARE + PADDLE_FEE_FIXED_USD : 0;
  const creditsUsd = Math.max(credits, 0) * creditCostUsd;
  const share = amountUsd > 0 ? (amountUsd - feeUsd - creditsUsd) / amountUsd : null;
  return {
    share,
    feeUsd,
    creditsUsd,
    isLow: share !== null && share < LOW_MARGIN_SHARE,
    isSmallAmount: amountUsd > 0 && amountUsd < SMALL_AMOUNT_USD,
  };
}

/** A dollar amount as the server takes it (more than 0, at most two decimals), or null. */
export function parseAmount(text: string): string | null {
  const value = decimalText(text);
  if (value === null) return null;
  const amount = Number(value);
  return amount > 0 && amount <= 100_000 ? value : null;
}

/** Whole credits as the server takes them (1 or more), or null. */
export function parseCredits(text: string): number | null {
  const value = text.trim();
  if (!WHOLE_NUMBER.test(value)) return null;
  const credits = Number(value);
  return credits >= 1 && credits <= 10_000_000 ? credits : null;
}
