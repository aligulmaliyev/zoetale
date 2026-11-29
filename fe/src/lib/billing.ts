import type { Locale } from "@/i18n/locales";
import type {
  BillingInterval,
  CatalogRead,
  PlanPriceRead,
  PlanRead,
  SubscriptionRead,
} from "@/lib/api-client";

/**
 * M42: plans and their prices (pure). A plan's price is real money, so it is shown in its
 * currency ("$12"); everything the studio spends is shown in credits.
 */

const DECIMAL: Record<Locale, string> = { en: ".", az: "," };

/** "$12", "$12.50"; Azerbaijani writes the decimal with a comma ("$12,50"). */
export function formatPlanPrice(amount: string, currency: string, locale: Locale): string {
  const value = Number(amount);
  const fixed = Number.isInteger(value) ? String(value) : value.toFixed(2);
  const text = fixed.replace(".", DECIMAL[locale]);
  return currency === "USD" ? `$${text}` : `${text} ${currency}`;
}

/** The plan's price for an interval, if it is sold that way. */
export function priceFor(plan: PlanRead, interval: BillingInterval): PlanPriceRead | null {
  return plan.prices.find((price) => price.interval === interval && price.is_available) ?? null;
}

/** A whole number entitlement (`monthly_credits`, `one_time_credits`, …), or null. */
export function entitlementNumber(
  entitlements: Record<string, unknown>,
  key: string,
): number | null {
  const value = entitlements[key];
  return typeof value === "number" ? value : null;
}

/** How much a year costs less than twelve months, in whole percent (0 when it does not). */
export function yearlySavingPercent(plan: PlanRead): number {
  const month = priceFor(plan, "month");
  const year = priceFor(plan, "year");
  if (!month || !year) {
    return 0;
  }
  const twelve = Number(month.amount_usd) * 12;
  if (!(twelve > 0)) {
    return 0;
  }
  return Math.max(0, Math.round((1 - Number(year.amount_usd) / twelve) * 100));
}

export type SubscriptionState = "active" | "ending" | "past_due" | "canceled" | "changing";

/** What the plan card says about the subscription. */
export function subscriptionState(subscription: SubscriptionRead): SubscriptionState {
  if (subscription.status === "canceled") {
    return "canceled";
  }
  if (subscription.status === "past_due") {
    return "past_due";
  }
  if (subscription.cancel_at_period_end) {
    return "ending";
  }
  if (subscription.scheduled_plan_code) {
    return "changing";
  }
  return "active";
}

/** The plans that are sold (Free is the default, not sold). */
export function paidPlans(plans: PlanRead[], isComingSoon = false): PlanRead[] {
  return plans.filter(
    (plan) =>
      !plan.is_draft &&
      plan.prices.some((price) => price.is_available || (isComingSoon && price.amount_usd)),
  );
}

/** M48: payments are switched off on the server (`BILLING_PROVIDER=off`): plans show their
 * published prices with "Coming soon", and nothing can be bought. */
export function isBillingOff(catalog: CatalogRead | null | undefined): boolean {
  return catalog?.provider === "off";
}

/** A localized name ({"en": …, "az": …}), English when the language has none. */
export function localized(
  names: Record<string, string> | null | undefined,
  locale: Locale,
): string {
  if (!names) {
    return "";
  }
  return names[locale] ?? names.en ?? Object.values(names)[0] ?? "";
}
