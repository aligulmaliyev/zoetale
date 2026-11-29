"use client";

import { CreditIcon } from "@/components/ui/credit-icon";
import { useOverview } from "@/hooks/use-admin";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { DEFAULT_CREDIT_COST_USD, formatCredits, toCredits } from "@/lib/credits";

/** Dollars per credit, from the overview (the server's `CREDIT_COST_USD`). */
export function useCreditCost(): number {
  const { data } = useOverview();
  const value = data ? Number(data.credit_cost_usd) : NaN;
  return value > 0 ? value : DEFAULT_CREDIT_COST_USD;
}

/** M42: the credits a dollar amount is to a customer, beside it: "◐ 300" (muted, mono icon;
 * read as "300 credits"). Nothing for an empty amount. */
export function CreditsOf({ usd }: { usd: string | number | null | undefined }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const cost = useCreditCost();
  const amount = Number(usd);
  if (usd === null || usd === undefined || usd === "" || !Number.isFinite(amount)) {
    return null;
  }
  const credits = (amount < 0 ? -1 : 1) * toCredits(Math.abs(amount), cost);
  const number = formatCredits(credits, locale);
  return (
    <span className="timecode inline-flex items-center gap-1 text-xs whitespace-nowrap text-muted">
      <span aria-hidden="true" className="inline-flex items-center gap-1">
        <CreditIcon size={12} variant="mono" />
        {number}
      </span>
      <span className="sr-only">{messages.credits.count(number, credits)}</span>
    </span>
  );
}
