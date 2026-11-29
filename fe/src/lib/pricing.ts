import type { BillingInterval, CatalogRead, PlanRead } from "@/lib/api-client";
import { entitlementNumber, priceFor } from "@/lib/billing";

/**
 * M44: the public pricing (landing and `/pricing`), pure. Prices are the catalog's; the
 * minutes of video use the server's own `credits_per_video_minute`, never a promise of ours.
 */

/** The credits a plan gives: every month, or (Free) once. */
export function planCredits(plan: PlanRead): { credits: number; isMonthly: boolean } | null {
  const monthly = entitlementNumber(plan.entitlements, "monthly_credits");
  if (monthly) {
    return { credits: monthly, isMonthly: true };
  }
  const once = entitlementNumber(plan.entitlements, "one_time_credits");
  return once ? { credits: once, isMonthly: false } : null;
}

/** ≈ whole minutes of finished video a plan's credits make, rounded down; null for none. */
export function planMinutes(plan: PlanRead, creditsPerVideoMinute: number): number | null {
  const credits = planCredits(plan);
  if (!credits || !(creditsPerVideoMinute > 0)) {
    return null;
  }
  return Math.floor(credits.credits / creditsPerVideoMinute);
}

/** A plan that costs nothing (no price at all). */
export function isFreePlan(plan: PlanRead): boolean {
  return plan.prices.length === 0;
}

/**
 * The card offers "Closed beta — request access" instead of a checkout while nothing can be
 * bought: the fake provider, a draft plan, or a price the provider does not sell.
 */
export function isClosedBeta(catalog: CatalogRead, plan: PlanRead, interval: BillingInterval) {
  if (catalog.provider === "fake" || plan.is_draft) {
    return true;
  }
  return !isFreePlan(plan) && priceFor(plan, interval) === null;
}

/** Whether the catalog is still a draft (any plan is), so prices may still change. */
export function isDraftCatalog(catalog: CatalogRead): boolean {
  return catalog.plans.some((plan) => plan.is_draft);
}

/** The price shown for an interval: the provider's price, or a draft price that is listed. */
export function displayPrice(plan: PlanRead, interval: BillingInterval) {
  return plan.prices.find((price) => price.interval === interval) ?? null;
}

/** The entitlement rows of the comparison table, in this order. */
export const COMPARED_ENTITLEMENTS = [
  "monthly_credits",
  "one_time_credits",
  "storage_quota_bytes",
  "max_render_resolution",
  "job_concurrency",
  "video_concurrency",
  "priority",
  "end_card",
] as const;

export type ComparedEntitlement = (typeof COMPARED_ENTITLEMENTS)[number];

/** The rows any plan has a value for (a row nobody has is left out). */
export function comparedRows(plans: PlanRead[]): ComparedEntitlement[] {
  return COMPARED_ENTITLEMENTS.filter((key) =>
    plans.some((plan) => plan.entitlements[key] !== undefined && plan.entitlements[key] !== null),
  );
}

/** Whole gigabytes of a byte count ("2" for 2 GiB), for the storage row. */
export function gigabytes(bytes: number): number {
  return Math.round(bytes / 1024 ** 3);
}

/**
 * `SoftwareApplication` offers for JSON-LD: only prices that can really be bought (not draft,
 * available), so a draft catalog has none.
 */
export function publicOffers(catalog: CatalogRead) {
  return catalog.plans.flatMap((plan) =>
    plan.is_draft
      ? []
      : plan.prices
          .filter((price) => price.is_available)
          .map((price) => ({
            name: plan.name.en ?? plan.code,
            price: price.amount_usd,
            priceCurrency: price.currency,
            interval: price.interval,
          })),
  );
}
