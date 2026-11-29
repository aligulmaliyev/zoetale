"use client";

import type { ReactNode } from "react";

import { CreditIcon, type CreditIconVariant } from "@/components/ui/credit-icon";
import { useCreditCost } from "@/hooks/use-billing";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { AMOUNT_SENTINEL, formatCredits, splitAroundAmount, toCredits } from "@/lib/credits";

/**
 * M42: an amount of credits, always the credit icon and the number ("◐ 1,240"); the word
 * "credits" is read out (screen readers) but not shown. `mono` inside coloured buttons and
 * muted text.
 */
const ICON_SIZES = { sm: 12, md: 14, lg: 22 } as const;
const TEXT_SIZES = { sm: "text-xs", md: "", lg: "text-2xl font-semibold" } as const;

export function Credits({
  value,
  size = "md",
  variant = "colour",
  isApproximate = false,
  className,
}: {
  value: number;
  size?: keyof typeof ICON_SIZES;
  variant?: CreditIconVariant;
  isApproximate?: boolean;
  className?: string;
}) {
  const { locale } = useLocale();
  const messages = useMessages();
  const number = formatCredits(value, locale);
  return (
    <span
      className={[
        "timecode inline-flex items-center gap-1 whitespace-nowrap",
        TEXT_SIZES[size],
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <span aria-hidden="true" className="inline-flex items-center gap-1">
        {isApproximate && <span>≈</span>}
        <CreditIcon size={ICON_SIZES[size]} variant={variant} />
        <span>{number}</span>
      </span>
      <span className="sr-only">
        {isApproximate
          ? messages.credits.approximately(messages.credits.count(number, value))
          : messages.credits.count(number, value)}
      </span>
    </span>
  );
}

/** A dollar amount from the API, shown in credits (rounded up like the server). */
export function Price({
  usd,
  ...props
}: { usd: number } & Omit<Parameters<typeof Credits>[0], "value">) {
  const creditCostUsd = useCreditCost();
  return <Credits value={toCredits(usd, creditCostUsd)} {...props} />;
}

/**
 * A translated sentence with an amount inside it ("Generate all clips · ◐ 120"): the message
 * function is called with a sentinel, and the amount is drawn where the sentinel landed.
 */
export function AmountText({
  usd,
  children,
  variant = "colour",
  isApproximate = false,
}: {
  usd: number;
  children: (amount: string) => string;
  variant?: CreditIconVariant;
  isApproximate?: boolean;
}): ReactNode {
  const parts = splitAroundAmount(children(AMOUNT_SENTINEL));
  if (parts === null) {
    return children("");
  }
  return (
    <>
      {parts[0]}
      <Price usd={usd} variant={variant} isApproximate={isApproximate} />
      {parts[1]}
    </>
  );
}

/** Plain text for places that take a string (`aria-label`, `title`): "38 credits". */
export function useCreditText(): (usd: number) => string {
  const creditCostUsd = useCreditCost();
  const { locale } = useLocale();
  const messages = useMessages();
  return (usd: number) => {
    const credits = toCredits(usd, creditCostUsd);
    return messages.credits.count(formatCredits(credits, locale), credits);
  };
}

/** M36's paid button label with its price ("Regenerate · ◐ 10"), mono for coloured buttons;
 * a free engine (0) or an unknown price shows the label alone. */
export function PricedLabel({ label, usd }: { label: string; usd: number | null | undefined }) {
  if (!usd) {
    return <>{label}</>;
  }
  return (
    <>
      {label} · <Price usd={usd} variant="mono" />
    </>
  );
}
