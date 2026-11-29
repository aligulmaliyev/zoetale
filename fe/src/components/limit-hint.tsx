"use client";

import { formatTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  isBillingDepleted,
  isHighDemand,
  isNetworkProblem,
  isQuotaExceeded,
  nextQuotaReset,
} from "@/lib/quota";

/**
 * Explains a limit on Google's side in the interface language: the platform's quota (HTTP
 * 429: nothing was charged, when the daily limit resets in the viewer's time), an overloaded
 * model (temporary; try again in a few minutes), or (M34, HTTP 402) an empty prepaid Gemini
 * balance. M42: the platform pays, so there is nothing for the user to set up in AI Studio.
 */
export function LimitHint({ errorMessage }: { errorMessage: string | null | undefined }) {
  const messages = useMessages();
  const { locale } = useLocale();
  if (isBillingDepleted(errorMessage)) {
    return <p className="text-sm">{messages.quota.billing}</p>;
  }
  if (isNetworkProblem(errorMessage)) {
    return <p className="text-sm">{messages.quota.network}</p>;
  }
  if (isHighDemand(errorMessage)) {
    return <p className="text-sm">{messages.quota.highDemand}</p>;
  }
  if (!isQuotaExceeded(errorMessage)) {
    return null;
  }
  return (
    <p className="text-sm">{messages.quota.body(formatTime(nextQuotaReset(new Date()), locale))}</p>
  );
}
