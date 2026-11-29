"use client";

import Link from "next/link";

import { useBillingMe } from "@/hooks/use-billing";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { routes } from "@/lib/routes";

/**
 * M45: under a video that ends with the Zoetale end card, which plan put it there and where
 * to remove it. The plan name comes from `GET /billing/me` ("Free" until it is known).
 */
export function EndCardNote({ className = "" }: { className?: string }) {
  const messages = useMessages();
  const { locale } = useLocale();
  const { data: billing } = useBillingMe();
  const plan = billing?.plan_name[locale] ?? billing?.plan_name.en ?? messages.endCard.freePlan;
  return (
    <p className={`flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs text-muted ${className}`}>
      <span>{messages.endCard.label(plan)}</span>
      <Link
        href={routes.billing}
        className="rounded-control font-medium text-primary underline underline-offset-2"
      >
        {messages.endCard.upgrade}
      </Link>
    </p>
  );
}
