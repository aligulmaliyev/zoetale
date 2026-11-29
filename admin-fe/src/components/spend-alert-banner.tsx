"use client";

import Link from "next/link";

import { Alert } from "@/components/ui/alert";
import { INLINE_LINK_CLASSES } from "@/components/ui/button";
import { useProviders } from "@/hooks/use-admin-ops";
import { useMessages } from "@/i18n/locale-provider";
import { formatUsd } from "@/lib/money";

/** M43 D1: a warning across the panel while a provider's spend today is over its alert. */
export function SpendAlertBanner() {
  const messages = useMessages();
  const text = messages.ops;
  const providers = useProviders();
  const over = (providers.data?.providers ?? []).filter((provider) => provider.is_over_alert);
  if (over.length === 0) return null;
  return (
    <Alert tone="warning">
      <ul className="flex flex-col gap-1">
        {over.map((provider) => (
          <li key={provider.provider}>
            {text.spendBanner(
              text.engineNames[provider.provider],
              formatUsd(provider.spend_today_usd),
              formatUsd(provider.alert_usd),
            )}
          </li>
        ))}
      </ul>
      <Link href="/providers" className={`mt-1 inline-block ${INLINE_LINK_CLASSES}`}>
        {text.spendBannerLink}
      </Link>
    </Alert>
  );
}
