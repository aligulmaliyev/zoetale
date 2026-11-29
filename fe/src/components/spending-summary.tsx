"use client";

import { AmountText, Price } from "@/components/credits";
import { useMessages } from "@/i18n/locale-provider";
import type { SpendingRead } from "@/lib/api-client";

/** "Spent: ◐ X" (with the limit, what is left, and what queued work reserves, for a series). */
export function SpendingSummary({ spending }: { spending: SpendingRead | undefined }) {
  const messages = useMessages();
  if (!spending) {
    return null;
  }
  const text = messages.spending;
  const unknownKinds = spending.unknown_price_kinds ?? [];
  const unknown =
    unknownKinds.length > 0
      ? text.unknownPrice(unknownKinds.map((kind) => text.kinds[kind]).join(", "))
      : null;

  return (
    <p className="text-sm text-muted-strong" title={text.spentHint}>
      <span className="font-medium text-foreground">
        <AmountText usd={spending.spent_usd}>{(spent) => text.spent(spent)}</AmountText>
        {spending.limit_usd !== null && (
          <>
            {" / "}
            <Price usd={spending.limit_usd} />
          </>
        )}
      </span>
      {unknown && (
        <span className="text-foreground" title={text.unknownPriceHint}>
          {" "}
          {unknown}
        </span>
      )}
      {spending.remaining_usd !== null && (
        <>
          {" · "}
          <AmountText usd={spending.remaining_usd}>{(amount) => text.remaining(amount)}</AmountText>
        </>
      )}
      {Boolean(spending.reserved_usd) && (
        <>
          {" · "}
          <AmountText usd={spending.reserved_usd ?? 0}>
            {(amount) => text.reserved(amount)}
          </AmountText>
        </>
      )}
    </p>
  );
}
