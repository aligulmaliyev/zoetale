"use client";

import Link from "next/link";
import { useState } from "react";

import { Credits } from "@/components/credits";
import { HEADLINE } from "@/components/landing/hero";
import { SectionIntro } from "@/components/landing/section-intro";
import { buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { BillingInterval, CatalogRead, PlanRead } from "@/lib/api-client";
import { formatPlanPrice, localized, yearlySavingPercent } from "@/lib/billing";
import {
  comparedRows,
  displayPrice,
  gigabytes,
  isClosedBeta,
  isDraftCatalog,
  isFreePlan,
  planCredits,
  planMinutes,
  type ComparedEntitlement,
} from "@/lib/pricing";
import { PRICING_HREF, PUBLIC_SECTION } from "@/lib/public-pages";
import {
  AccessCtaLink,
  useAccessCta,
  useHasSession,
  useIsSignupOpen,
  usePublicGift,
} from "@/components/landing/session-hint";
import { requestSignInModal } from "@/components/sign-in-page";
import { routes } from "@/lib/routes";

/** Where a buyer goes once checkout is open: sign in, then Plan & billing. */
/** Plans you can buy start at Plan & billing: signed in, or after signing in (M46). */
const GET_STARTED_HREF = `/sign-in?next=${encodeURIComponent(routes.billing)}`;

/**
 * M44: the plans from `GET /public/catalog`: a monthly / yearly toggle, plan cards with their
 * credits and ≈ minutes of video, the packs, and a comparison table. While nothing can be
 * bought (the fake provider or a draft catalog) every card asks for access instead.
 */
export function PricingSection({
  catalog,
  isLanding,
  isFullPage = false,
}: {
  catalog: CatalogRead | null;
  isLanding: boolean;
  isFullPage?: boolean;
}) {
  const messages = useMessages();
  const text = messages.landing.pricing;
  const [interval, setBillingInterval] = useState<BillingInterval>("month");
  const cta = useAccessCta(isLanding);
  const requestHref = cta.href;
  const isOpen = useIsSignupOpen();
  const saving = catalog ? Math.max(0, ...catalog.plans.map(yearlySavingPercent)) : 0;
  const hasYearly = catalog?.plans.some((plan) => plan.prices.some((p) => p.interval === "year"));

  return (
    <section
      id="pricing"
      aria-labelledby="pricing-heading"
      className="scroll-mt-20 border-t border-border bg-surface-inset"
    >
      <div className={`${PUBLIC_SECTION} py-20 sm:py-24`}>
        <div className="flex flex-col gap-6 md:flex-row md:items-end md:justify-between">
          <SectionIntro
            eyebrow={text.eyebrow}
            title={isFullPage ? messages.landing.pricingPage.title : text.title}
            intro={text.intro}
            headingId="pricing-heading"
            headingLevel={isFullPage ? 1 : 2}
          />
          {catalog && hasYearly && (
            <div
              role="radiogroup"
              aria-label={text.intervalLabel}
              className="inline-flex self-start rounded-pill border border-border bg-surface p-1 md:self-auto"
            >
              {(["month", "year"] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  role="radio"
                  aria-checked={interval === item}
                  onClick={() => setBillingInterval(item)}
                  className={`inline-flex min-h-control items-center gap-2 rounded-pill px-4 text-sm font-medium transition-colors motion-reduce:transition-none ${FOCUS_RING} ${
                    interval === item
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-strong hover:text-foreground"
                  }`}
                >
                  {item === "month" ? text.monthly : text.yearly}
                  {item === "year" && saving > 0 && (
                    <span
                      className={`rounded-pill px-1.5 text-2xs ${
                        interval === item
                          ? "bg-primary-foreground/20"
                          : "bg-success-surface text-success-strong"
                      }`}
                    >
                      {text.save(saving)}
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>

        {catalog === null ? (
          <div className="mt-12 flex flex-col items-start gap-4 rounded-card border border-border bg-surface p-6">
            <p className="text-sm text-muted-strong">
              {isOpen ? messages.landing.open.unavailable : text.unavailable}
            </p>
            <AccessCtaLink isLanding={isLanding} className={buttonClasses("primary", "md")} />
          </div>
        ) : (
          <>
            <GiftBand />
            <ul className="mt-12 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {catalog.plans.map((plan) => (
                <li key={plan.id} className="reveal">
                  <PlanCard
                    plan={plan}
                    catalog={catalog}
                    interval={interval}
                    requestHref={requestHref}
                    isFullPage={isFullPage}
                  />
                </li>
              ))}
            </ul>
            <p className="mt-4 text-xs text-muted">{text.taxNote}</p>
            {isDraftCatalog(catalog) && (
              <p className="mt-1 text-xs text-muted">
                {isOpen ? messages.landing.open.draftNote : text.draftNote}
              </p>
            )}
            {catalog.packs.length > 0 && <Packs catalog={catalog} isFullPage={isFullPage} />}
            <Comparison catalog={catalog} isOpen={isFullPage} />
          </>
        )}
      </div>
    </section>
  );
}

/** M47: "Launch gift: 250 free credits for the first 50 creators — 13 left", above the
 * plans while sign-up is open and the gift has places; nothing otherwise. */
function GiftBand() {
  const messages = useMessages();
  const gift = usePublicGift();
  if (!gift || gift.max_claims === null || gift.remaining === null) {
    return null;
  }
  return (
    <div className="reveal mt-10 flex flex-col gap-1 rounded-card border border-primary/40 bg-primary-soft px-5 py-4 sm:flex-row sm:items-center sm:gap-3">
      <span className="flex items-center gap-2 font-medium text-primary-ink">
        <Icon name="sparkle" className="size-4 shrink-0" />
        {messages.landing.open.giftLabel}
      </span>
      <span className="text-sm text-muted-strong">
        {messages.landing.open.giftLine(gift.credits, gift.max_claims, gift.remaining)}
      </span>
    </div>
  );
}

function PlanCard({
  plan,
  catalog,
  interval,
  requestHref,
  isFullPage,
}: {
  plan: PlanRead;
  catalog: CatalogRead;
  interval: BillingInterval;
  requestHref: string;
  isFullPage: boolean;
}) {
  // On `/pricing` the section title is the page's h1, so the cards' titles are h2.
  const Heading = isFullPage ? "h2" : "h3";
  const messages = useMessages();
  const text = messages.landing.pricing;
  const { locale } = useLocale();
  const getStartedHref = useHasSession() ? routes.billing : GET_STARTED_HREF;
  const price =
    displayPrice(plan, interval) ?? displayPrice(plan, "month") ?? displayPrice(plan, "year");
  const credits = planCredits(plan);
  const minutes = planMinutes(plan, catalog.credits_per_video_minute);
  const resolution = plan.entitlements.max_render_resolution;
  const storage = plan.entitlements.storage_quota_bytes;
  const description = localized(plan.description, locale);
  const isBeta = isClosedBeta(catalog, plan, interval);
  const isOpen = useIsSignupOpen();
  const hasSession = useHasSession();

  return (
    <article className="flex h-full flex-col gap-5 rounded-card border border-border bg-surface p-5">
      <div className="flex flex-col gap-1">
        <Heading className={`${HEADLINE} text-xl`}>{localized(plan.name, locale)}</Heading>
        {description && <p className="text-sm text-muted-strong">{description}</p>}
      </div>
      <p className="flex items-baseline gap-1.5">
        <span className={`${HEADLINE} text-4xl`}>
          {isFreePlan(plan) || !price
            ? formatPlanPrice("0", "USD", locale)
            : formatPlanPrice(price.amount_usd, price.currency, locale)}
        </span>
        {price && !isFreePlan(plan) && (
          <span className="text-sm text-muted">
            {price.interval === "month" ? text.perMonth : text.perYear}
          </span>
        )}
      </p>
      <ul className="flex flex-1 flex-col gap-2 text-sm">
        {credits && (
          <li className="flex flex-wrap items-center gap-x-1.5">
            <Credits value={credits.credits} />
            <span className="text-muted-strong">
              {credits.isMonthly ? text.creditsMonthly : text.creditsOnce}
            </span>
          </li>
        )}
        {minutes !== null && minutes > 0 && (
          <li className="text-muted-strong">{text.minutes(minutes)}</li>
        )}
        {typeof resolution === "string" && (
          <li className="flex items-center gap-2 text-muted-strong">
            <Icon name="check" className="size-3.5 shrink-0 text-success-strong" />
            {messages.billing.resolution(resolution)}
          </li>
        )}
        {typeof storage === "number" && (
          <li className="flex items-center gap-2 text-muted-strong">
            <Icon name="check" className="size-3.5 shrink-0 text-success-strong" />
            {text.compare.rows.storage_quota_bytes}: {text.compare.gigabytes(gigabytes(storage))}
          </li>
        )}
        {plan.entitlements.end_card === false && (
          <li className="flex items-center gap-2 text-muted-strong">
            <Icon name="check" className="size-3.5 shrink-0 text-success-strong" />
            {messages.billing.noEndCard}
          </li>
        )}
      </ul>
      {isOpen && isFreePlan(plan) ? (
        // M47: sign-up is open: Free starts now (the sign-in card, or the studio).
        <Link
          href={hasSession ? routes.home : "/sign-in"}
          onClick={hasSession ? undefined : requestSignInModal}
          className={`${buttonClasses("primary", "md")} w-full`}
        >
          {hasSession ? messages.landing.openStudio : messages.landing.open.startFree}
        </Link>
      ) : isOpen && isBeta ? (
        // Nothing can be bought yet (no Paddle, or a draft): the price stays, coming soon.
        <button type="button" disabled className={`${buttonClasses("secondary", "md")} w-full`}>
          {text.availableSoon}
        </button>
      ) : isBeta ? (
        <a href={requestHref} className={`${buttonClasses("secondary", "md")} w-full`}>
          {text.closedBeta}
        </a>
      ) : (
        <Link href={getStartedHref} className={`${buttonClasses("primary", "md")} w-full`}>
          {text.getStarted}
        </Link>
      )}
    </article>
  );
}

function Packs({ catalog, isFullPage }: { catalog: CatalogRead; isFullPage: boolean }) {
  const Heading = isFullPage ? "h2" : "h3";
  const messages = useMessages();
  const text = messages.landing.pricing.packs;
  const { locale } = useLocale();
  return (
    <div className="reveal mt-12 flex flex-col gap-4">
      <div>
        <Heading className={`${HEADLINE} text-xl`}>{text.title}</Heading>
        <p className="mt-1 text-sm text-muted-strong">{text.intro}</p>
      </div>
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {catalog.packs.map((pack) => (
          <li
            key={pack.id}
            className="flex items-center justify-between gap-3 rounded-card border border-border bg-surface px-4 py-3"
          >
            <span className="flex flex-col gap-0.5">
              <span className="text-sm font-medium">{localized(pack.name, locale)}</span>
              <Credits value={pack.credits} size="sm" />
            </span>
            <span className="flex flex-col items-end gap-0.5">
              <span className="timecode text-sm">
                {formatPlanPrice(pack.amount_usd, pack.currency, locale)}
              </span>
              {!pack.is_available && (
                <span className="text-2xs text-muted">
                  {messages.landing.pricing.availableSoon}
                </span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function cellText(
  plan: PlanRead,
  key: ComparedEntitlement,
  messages: Messages,
): { text: string; isIncluded: boolean | null } {
  const text = messages.landing.pricing.compare;
  const value = plan.entitlements[key];
  if (value === undefined || value === null) {
    return { text: text.none, isIncluded: null };
  }
  switch (key) {
    case "storage_quota_bytes":
      return { text: text.gigabytes(gigabytes(Number(value))), isIncluded: null };
    case "priority":
      return Number(value) > 0
        ? { text: text.yes, isIncluded: true }
        : { text: text.no, isIncluded: false };
    case "end_card":
      return value === false
        ? { text: text.yes, isIncluded: true }
        : { text: text.no, isIncluded: false };
    default:
      return { text: String(value), isIncluded: null };
  }
}

function Comparison({ catalog, isOpen }: { catalog: CatalogRead; isOpen: boolean }) {
  const messages = useMessages();
  const text = messages.landing.pricing.compare;
  const { locale } = useLocale();
  const rows = comparedRows(catalog.plans);
  if (rows.length === 0) {
    return null;
  }
  const table = (
    <div className="relative overflow-x-auto rounded-card border border-border bg-surface">
      <table className="w-full min-w-[36rem] text-left text-sm">
        <caption className="sr-only">{text.title}</caption>
        <thead>
          <tr className="border-b border-border">
            <th scope="col" className="px-4 py-3 text-xs font-medium text-muted">
              {text.feature}
            </th>
            {catalog.plans.map((plan) => (
              <th key={plan.id} scope="col" className="px-4 py-3 font-semibold">
                {localized(plan.name, locale)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((key) => (
            <tr key={key} className="border-b border-border last:border-b-0">
              <th scope="row" className="px-4 py-3 font-normal text-muted-strong">
                {text.rows[key]}
              </th>
              {catalog.plans.map((plan) => {
                const cell = cellText(plan, key, messages);
                const isCredits =
                  (key === "monthly_credits" || key === "one_time_credits") &&
                  typeof plan.entitlements[key] === "number";
                return (
                  <td key={plan.id} className="px-4 py-3">
                    {isCredits ? (
                      <Credits value={Number(plan.entitlements[key])} size="sm" />
                    ) : cell.isIncluded === null ? (
                      <span className="timecode">{cell.text}</span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5">
                        <Icon
                          name={cell.isIncluded ? "check" : "close"}
                          className={`size-3.5 ${cell.isIncluded ? "text-success-strong" : "text-faint"}`}
                        />
                        <span className={cell.isIncluded ? "" : "text-muted"}>{cell.text}</span>
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  if (isOpen) {
    return (
      <div className="reveal mt-12 flex flex-col gap-4">
        <h2 className={`${HEADLINE} text-xl`}>{text.title}</h2>
        {table}
      </div>
    );
  }
  return (
    <div className="reveal mt-12 flex flex-col gap-4">
      <details className="group">
        <summary
          className={`inline-flex cursor-pointer list-none items-center gap-2 rounded-control text-sm font-medium [&::-webkit-details-marker]:hidden ${FOCUS_RING}`}
        >
          {text.title}
          <Icon
            name="chevronDown"
            className="size-4 text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
          />
        </summary>
        <div className="mt-4">{table}</div>
      </details>
      <Link
        href={PRICING_HREF}
        className={`self-start text-sm text-primary underline-offset-4 hover:underline ${FOCUS_RING} rounded-control`}
      >
        {messages.landing.pricing.fullPricing}
      </Link>
    </div>
  );
}
