"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { RegenerationCounts, SpendingPanel } from "@/components/account-spending";
import { Credits } from "@/components/credits";
import { RedeemGiftButton, RedeemGiftDialog } from "@/components/gifts";
import { buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { CreditIcon } from "@/components/ui/credit-icon";
import { PanelDialog } from "@/components/ui/panel-dialog";
import { Zoe } from "@/components/zoe";
import { useAccountSpending, useRegenerations } from "@/hooks/use-activity";
import { useBillingMe, useCatalog } from "@/hooks/use-billing";
import { usePopover } from "@/hooks/use-popover";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { setCreditProblemHandler, type ApiError } from "@/lib/api-client";
import { videoMinutes } from "@/lib/credits";
import { canBuyCredits } from "@/lib/gifts";
import { routes } from "@/lib/routes";

const CHIP = `flex h-7 items-center gap-2 rounded-control border border-border-strong bg-surface-subtle px-3 text-xs font-medium whitespace-nowrap text-foreground hover:bg-surface-raised ${FOCUS_RING}`;
const PANEL =
  "absolute top-full right-0 z-40 mt-2 flex w-80 flex-col gap-3 rounded-card border border-border-strong bg-surface p-3 shadow-high";

/** M42: the top bar's credits (in place of the spending chip): what is available now, and a
 * panel with the buckets, what running work holds, this month's use, and Plan & billing. */
export function CreditsButton({ pathname }: { pathname: string }) {
  const messages = useMessages();
  const text = messages.credits;
  const billing = useBillingMe();
  const catalog = useCatalog();
  const { isOpen, setIsOpen, containerRef, buttonRef } = usePopover(pathname);
  const { data: spending } = useAccountSpending();
  const regenerations = useRegenerations(isOpen);
  const credits = billing.data?.credits;
  const { locale } = useLocale();
  const planName = billing.data
    ? (billing.data.plan_name[locale] ?? billing.data.plan_name.en ?? billing.data.plan_code)
    : null;

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={text.chipTitle}
        onClick={() => setIsOpen((open) => !open)}
        className={CHIP}
      >
        {credits === undefined ? (
          <span className="flex items-center gap-1 text-muted">
            <CreditIcon size={14} />
            <span aria-hidden="true">…</span>
            <span className="sr-only">{text.loading}</span>
          </span>
        ) : credits.is_unlimited ? (
          <span className="flex items-center gap-1">
            <CreditIcon size={14} />
            {text.unlimited}
          </span>
        ) : (
          <Credits value={credits.available} />
        )}
      </button>
      {isOpen && (
        <div role="dialog" aria-label={text.panelTitle} className={PANEL}>
          {credits && (
            <div className="flex flex-col gap-1">
              <p className="text-xs text-muted">{text.available}</p>
              {credits.is_unlimited ? (
                <p className="text-2xl font-semibold">{text.unlimited}</p>
              ) : (
                <Credits value={credits.available} size="lg" />
              )}
              {!credits.is_unlimited && (
                <dl className="mt-1 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-xs">
                  <dt className="text-muted">{text.monthly}</dt>
                  <dd>
                    <Credits value={credits.monthly} size="sm" />
                  </dd>
                  <dt className="text-muted">{text.lasting}</dt>
                  <dd>
                    <Credits value={credits.lasting} size="sm" />
                  </dd>
                  {credits.held > 0 && (
                    <>
                      <dt className="text-muted">{text.held}</dt>
                      <dd>
                        <Credits value={credits.held} size="sm" />
                      </dd>
                    </>
                  )}
                </dl>
              )}
              {!credits.is_unlimited && catalog.data && (
                <p className="text-2xs text-muted">
                  {text.minutes(
                    videoMinutes(credits.available, catalog.data.credits_per_video_minute),
                  )}
                </p>
              )}
            </div>
          )}
          {credits && !credits.is_unlimited && (
            <div className="border-t border-divider pt-3">
              <RedeemGiftButton variant="ghost" onOpen={() => setIsOpen(false)} />
            </div>
          )}
          <div className="flex items-center justify-between gap-2 border-t border-divider pt-3">
            {planName && <span className="text-xs text-muted-strong">{text.plan(planName)}</span>}
            <Link
              href={routes.billing}
              onClick={() => setIsOpen(false)}
              className={buttonClasses("secondary", "sm")}
            >
              {text.planAndBilling}
            </Link>
          </div>
          <div className="border-t border-divider pt-3">
            <SpendingPanel spending={spending} />
          </div>
          <RegenerationCounts counts={regenerations.data} />
        </div>
      )}
    </div>
  );
}

/** M42: `409 insufficient_credits` anywhere opens this: what was needed, what is left, and
 * the ways out (buy credits, change plan). M47: while nothing can be bought (no Paddle, or a
 * draft catalog) a gift code is the way, and paid plans are "coming soon". */
export function InsufficientCreditsDialog() {
  const messages = useMessages();
  const text = messages.credits.insufficient;
  const catalog = useCatalog();
  const [problem, setProblem] = useState<{ needed: number; available: number } | null>(null);
  const [isRedeeming, setIsRedeeming] = useState(false);

  useEffect(
    () =>
      setCreditProblemHandler((error: ApiError) => {
        const { needed, available } = error.details;
        setProblem({
          needed: typeof needed === "number" ? needed : 0,
          available: typeof available === "number" ? available : 0,
        });
      }),
    [],
  );

  if (problem === null) {
    return null;
  }
  const close = () => {
    setProblem(null);
    setIsRedeeming(false);
  };
  if (isRedeeming) {
    return <RedeemGiftDialog onClose={close} />;
  }
  const canBuy = canBuyCredits(catalog.data);
  return (
    <PanelDialog title={text.title} onClose={close} widthClassName="max-w-md">
      <div className="flex flex-col gap-4 text-sm">
        <Zoe pose="oops" size={96} className="self-center" />
        <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1">
          <dt className="text-muted">{text.needed}</dt>
          <dd>
            <Credits value={problem.needed} />
          </dd>
          <dt className="text-muted">{text.available}</dt>
          <dd>
            <Credits value={problem.available} />
          </dd>
        </dl>
        <p className="text-muted-strong">{canBuy ? text.body : text.bodyNoPurchase}</p>
        {canBuy ? (
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              onClick={() => setIsRedeeming(true)}
              className={buttonClasses("ghost")}
            >
              {messages.gifts.redeem}
            </button>
            <Link
              href={`${routes.billing}#plans`}
              onClick={close}
              className={buttonClasses("secondary")}
            >
              {text.changePlan}
            </Link>
            <Link
              href={`${routes.billing}#credits`}
              onClick={close}
              className={buttonClasses("primary")}
            >
              {text.buyCredits}
            </Link>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted">{text.comingSoon}</span>
            <button
              type="button"
              onClick={() => setIsRedeeming(true)}
              className={buttonClasses("primary")}
            >
              {messages.gifts.redeem}
            </button>
          </div>
        )}
      </div>
    </PanelDialog>
  );
}
