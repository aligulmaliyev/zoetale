"use client";

import { createContext, useContext, useState } from "react";

import { Credits } from "@/components/credits";
import { RedeemGiftButton } from "@/components/gifts";
import { PageHeader, pageClasses } from "@/components/page-header";
import { ErrorAlert } from "@/components/ui/alert";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import {
  useBillingMe,
  useCancelSubscription,
  useCatalog,
  useChangePlan,
  useCreditEntries,
  useOpenPortal,
  useResumeSubscription,
  useStartCheckout,
  useTransactions,
} from "@/hooks/use-billing";
import { formatDate } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type {
  BillingInterval,
  BillingMeRead,
  CatalogRead,
  CheckoutStartRead,
  CreditPackRead,
  PlanRead,
} from "@/lib/api-client";
import { mediaUrl } from "@/lib/api-client";
import {
  entitlementNumber,
  formatPlanPrice,
  isBillingOff,
  localized,
  paidPlans,
  priceFor,
  subscriptionState,
  yearlySavingPercent,
  type SubscriptionState,
} from "@/lib/billing";
import { videoMinutes } from "@/lib/credits";
import { openPaddleCheckout } from "@/lib/paddle";

const STATE_TONES: Record<SubscriptionState, BadgeTone> = {
  active: "success",
  changing: "info",
  ending: "warning",
  past_due: "danger",
  canceled: "neutral",
};

/** M42: Plan & billing: the plan and credits, plans to choose, credit packs, payments, and
 * the credit history. */
export function BillingPage() {
  const messages = useMessages();
  const text = messages.billing;
  const catalog = useCatalog();
  const billing = useBillingMe();
  const [coupon, setCoupon] = useState("");

  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <PageHeader title={text.title} intro={text.intro} />
      {(catalog.error || billing.error) && <ErrorAlert error={catalog.error ?? billing.error} />}
      {!catalog.data || !billing.data ? (
        !(catalog.error || billing.error) && <Spinner />
      ) : (
        <>
          <CurrentPlan billing={billing.data} catalog={catalog.data} />
          {!billing.data.credits.is_unlimited && <GiftCodeCard />}
          <CouponContext.Provider value={coupon.trim()}>
            <Plans billing={billing.data} catalog={catalog.data} />
            <Packs packs={catalog.data.packs} isUnlimited={billing.data.credits.is_unlimited} />
          </CouponContext.Provider>
          {!billing.data.credits.is_unlimited && (
            <CouponField value={coupon} onChange={setCoupon} />
          )}
          <Payments catalog={catalog.data} />
          <CreditHistory />
        </>
      )}
    </main>
  );
}

/** M47: "Have a gift code?" above the plans: the redeem dialog. */
function GiftCodeCard() {
  const text = useMessages().gifts;
  return (
    <section aria-labelledby="gift-code">
      <Card className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 id="gift-code" className="text-sm font-semibold">
            {text.cardTitle}
          </h2>
          <p className="mt-1 text-xs text-muted-strong">{text.cardBody}</p>
        </div>
        <RedeemGiftButton />
      </Card>
    </section>
  );
}

/** M43: the promo code typed on the page, sent with every checkout started from it. */
const CouponContext = createContext("");

const COUPON_MAX_LENGTH = 40;

function CouponField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const text = useMessages().billing;
  return (
    <section aria-labelledby="coupon" className="flex flex-col gap-2">
      <h2 id="coupon" className="text-sm font-semibold">
        {text.couponTitle}
      </h2>
      <div className="max-w-xs">
        <Field label={text.couponLabel} hint={text.couponHint}>
          {(props) => (
            <input
              {...props}
              value={value}
              maxLength={COUPON_MAX_LENGTH}
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => onChange(event.target.value.toUpperCase())}
              className={`${INPUT_CLASSES} timecode`}
            />
          )}
        </Field>
      </div>
    </section>
  );
}

/** Where a started checkout goes next: our checkout page (fake), or Paddle's overlay. */
function useCheckoutLauncher() {
  const coupon = useContext(CouponContext);
  const { locale } = useLocale();
  const start = useStartCheckout();
  const [launchError, setLaunchError] = useState<unknown>(null);
  async function go(started: CheckoutStartRead) {
    if (started.kind === "redirect" && started.url) {
      window.location.assign(started.url);
      return;
    }
    try {
      await openPaddleCheckout(started, locale);
    } catch (error) {
      setLaunchError(error);
    }
  }
  return {
    isPending: start.isPending,
    error: start.error ?? launchError,
    reset: () => {
      start.reset();
      setLaunchError(null);
    },
    buy: (body: { plan_price_id: string } | { credit_pack_id: string }) =>
      start.mutate(coupon ? { ...body, coupon_code: coupon } : body, {
        onSuccess: (started) => void go(started),
      }),
  };
}

function CurrentPlan({ billing, catalog }: { billing: BillingMeRead; catalog: CatalogRead }) {
  const messages = useMessages();
  const text = messages.billing;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const cancel = useCancelSubscription();
  const resume = useResumeSubscription();
  const portal = useOpenPortal();
  const [isConfirmingCancel, setIsConfirmingCancel] = useState(false);
  const { credits, subscription } = billing;
  const state = subscription ? subscriptionState(subscription) : null;
  const planName = (code: string | null) =>
    localized(catalog.plans.find((plan) => plan.code === code)?.name, locale) || (code ?? "");
  const total = credits.monthly + credits.lasting;

  return (
    <section aria-labelledby="current-plan" className="flex flex-col gap-4">
      <Card className="flex flex-col gap-5 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <p className="slate text-muted">{text.currentPlan}</p>
            <h2
              id="current-plan"
              className="font-display text-2xl font-semibold tracking-[-0.02em]"
            >
              {localized(billing.plan_name, locale) || billing.plan_code}
            </h2>
            {subscription && state && (
              <p className="text-sm text-muted-strong">
                {state === "ending"
                  ? text.endsOn(formatDate(subscription.current_period_end, locale))
                  : state === "past_due"
                    ? text.pastDue(
                        subscription.grace_ends_at
                          ? formatDate(subscription.grace_ends_at, locale)
                          : "",
                      )
                    : state === "changing"
                      ? text.changesOn(
                          planName(subscription.scheduled_plan_code),
                          formatDate(subscription.current_period_end, locale),
                        )
                      : state === "active"
                        ? text.renewsOn(formatDate(subscription.current_period_end, locale))
                        : text.canceled}
              </p>
            )}
            {!subscription && !credits.is_unlimited && (
              <p className="text-sm text-muted-strong">{text.freeIntro}</p>
            )}
          </div>
          {subscription && state && <Badge tone={STATE_TONES[state]}>{text.states[state]}</Badge>}
        </div>

        <div className="flex flex-col gap-2">
          <p className="text-xs text-muted">{messages.credits.available}</p>
          {credits.is_unlimited ? (
            <p className="text-2xl font-semibold">{messages.credits.unlimited}</p>
          ) : (
            <>
              <Credits value={credits.available} size="lg" />
              {total > 0 && (
                <div
                  aria-hidden="true"
                  className="flex h-2 w-full gap-0.5 overflow-hidden rounded-pill bg-surface-subtle"
                >
                  <span
                    className="h-full bg-primary"
                    style={{ width: `${(credits.monthly / total) * 100}%` }}
                  />
                  <span
                    className="h-full bg-info"
                    style={{ width: `${(credits.lasting / total) * 100}%` }}
                  />
                </div>
              )}
              <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs">
                <div className="flex items-center gap-2">
                  <span aria-hidden="true" className="size-2 rounded-pill bg-primary" />
                  <dt className="text-muted">{messages.credits.monthly}</dt>
                  <dd>
                    <Credits value={credits.monthly} size="sm" />
                  </dd>
                </div>
                <div className="flex items-center gap-2">
                  <span aria-hidden="true" className="size-2 rounded-pill bg-info" />
                  <dt className="text-muted">{messages.credits.lasting}</dt>
                  <dd>
                    <Credits value={credits.lasting} size="sm" />
                  </dd>
                </div>
                {credits.held > 0 && (
                  <div className="flex items-center gap-2">
                    <dt className="text-muted">{messages.credits.held}</dt>
                    <dd>
                      <Credits value={credits.held} size="sm" />
                    </dd>
                  </div>
                )}
              </dl>
              <p className="text-xs text-muted">
                {messages.credits.minutes(
                  videoMinutes(credits.available, catalog.credits_per_video_minute),
                )}
                {" · "}
                {text.monthlyNote}
              </p>
            </>
          )}
        </div>

        {subscription && (
          <div className="flex flex-wrap gap-2 border-t border-divider pt-4">
            {state === "ending" ? (
              <Button
                variant="primary"
                isLoading={resume.isPending}
                onClick={() =>
                  resume.mutate(undefined, {
                    onSuccess: () => showToast({ tone: "success", message: text.resumed }),
                  })
                }
              >
                {text.resume}
              </Button>
            ) : (
              state !== "canceled" && (
                <Button variant="ghost" onClick={() => setIsConfirmingCancel(true)}>
                  {text.cancel}
                </Button>
              )
            )}
            {billing.has_portal && (
              <Button
                isLoading={portal.isPending}
                onClick={() => {
                  // M52: the tab opens during the click (a tab opened after the request
                  // returns is a pop-up browsers block), then goes to the portal.
                  const tab = window.open("", "_blank");
                  if (tab) {
                    tab.opener = null;
                  }
                  portal.mutate(undefined, {
                    onSuccess: (url) => {
                      if (url && tab) {
                        tab.location.replace(url);
                      } else if (url) {
                        window.location.assign(url);
                      } else {
                        tab?.close();
                      }
                    },
                    onError: () => tab?.close(),
                  });
                }}
              >
                {text.portal}
              </Button>
            )}
          </div>
        )}
        {[cancel.error, resume.error, portal.error].map(
          (error, index) => error && <ErrorAlert key={index} error={error} />,
        )}
      </Card>
      <ConfirmDialog
        isOpen={isConfirmingCancel}
        title={text.cancelTitle}
        confirmLabel={text.cancelConfirm}
        isConfirming={cancel.isPending}
        onConfirm={() =>
          cancel.mutate(undefined, {
            onSuccess: () => showToast({ tone: "success", message: text.canceledNotice }),
            onSettled: () => setIsConfirmingCancel(false),
          })
        }
        onCancel={() => setIsConfirmingCancel(false)}
      >
        <p>
          {subscription
            ? text.cancelBody(formatDate(subscription.current_period_end, locale))
            : null}
        </p>
      </ConfirmDialog>
    </section>
  );
}

function Plans({ billing, catalog }: { billing: BillingMeRead; catalog: CatalogRead }) {
  const messages = useMessages();
  const text = messages.billing;
  const [interval, setInterval] = useState<BillingInterval>(
    billing.subscription?.interval ?? "month",
  );
  const isComingSoon = isBillingOff(catalog);
  const plans = paidPlans(catalog.plans, isComingSoon);
  const saving = Math.max(0, ...plans.map(yearlySavingPercent));
  if (plans.length === 0 || billing.credits.is_unlimited) {
    return null;
  }
  return (
    <section aria-labelledby="plans" id="plans" className="flex scroll-mt-16 flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="plans" className="text-lg font-semibold">
          {text.plansTitle}
        </h2>
        <div
          role="radiogroup"
          aria-label={text.interval}
          className="flex rounded-control border border-border-strong p-0.5 text-xs"
        >
          {(["month", "year"] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={interval === value}
              onClick={() => setInterval(value)}
              className={`rounded-control px-3 py-1 font-medium ${
                interval === value ? "bg-surface-raised text-foreground" : "text-muted"
              }`}
            >
              {value === "month" ? text.monthly : text.yearly}
              {value === "year" && saving > 0 && (
                <span className="ml-1 text-primary-ink">{text.save(saving)}</span>
              )}
            </button>
          ))}
        </div>
      </div>
      <ul className="grid gap-3 sm:grid-cols-3">
        {plans.map((plan) => (
          <li key={plan.id}>
            <PlanCard
              plan={plan}
              interval={interval}
              billing={billing}
              isComingSoon={isComingSoon}
            />
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">
        {isComingSoon ? messages.landing.open.draftNote : text.plansNote}
      </p>
    </section>
  );
}

function PlanCard({
  plan,
  interval,
  billing,
  isComingSoon,
}: {
  plan: PlanRead;
  interval: BillingInterval;
  billing: BillingMeRead;
  /** M48: billing is off: the published price, and "Coming soon" instead of a button. */
  isComingSoon: boolean;
}) {
  const messages = useMessages();
  const text = messages.billing;
  const { locale } = useLocale();
  const { showToast } = useToast();
  const checkout = useCheckoutLauncher();
  const change = useChangePlan();
  const price = isComingSoon
    ? (plan.prices.find((item) => item.interval === interval) ?? null)
    : priceFor(plan, interval);
  const monthly = entitlementNumber(plan.entitlements, "monthly_credits");
  const subscription = billing.subscription;
  const isCurrent =
    subscription !== null &&
    subscription.status !== "canceled" &&
    subscription.plan_code === plan.code &&
    subscription.interval === interval;
  const hasSubscription = subscription !== null && subscription.status !== "canceled";
  const resolution = plan.entitlements.max_render_resolution;

  return (
    <Card
      className={`flex h-full flex-col gap-3 p-4 ${isCurrent ? "border-primary ring-1 ring-primary" : ""}`}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold">{localized(plan.name, locale)}</h3>
        {isCurrent && <Badge tone="accent">{text.current}</Badge>}
      </div>
      {price ? (
        <p>
          <span className="font-display text-2xl font-semibold tracking-[-0.02em]">
            {formatPlanPrice(price.amount_usd, price.currency, locale)}
          </span>{" "}
          <span className="text-xs text-muted">
            {interval === "month" ? text.perMonth : text.perYear}
          </span>
        </p>
      ) : (
        <p className="text-sm text-muted">{text.notSoldThisWay}</p>
      )}
      <ul className="flex flex-1 flex-col gap-1 text-xs text-muted-strong">
        {monthly !== null && (
          <li className="flex items-center gap-1">
            <Credits value={monthly} size="sm" /> {text.everyMonth}
          </li>
        )}
        {typeof resolution === "string" && <li>{text.resolution(resolution)}</li>}
        {entitlementNumber(plan.entitlements, "priority") ? <li>{text.priority}</li> : null}
        {plan.entitlements.end_card === false && <li>{text.noEndCard}</li>}
        {localized(plan.description, locale) && <li>{localized(plan.description, locale)}</li>}
      </ul>
      {price && isCurrent && subscription.scheduled_plan_code && !isComingSoon && (
        <Button
          variant="secondary"
          isLoading={change.isPending}
          onClick={() =>
            change.mutate(price.id, {
              onSuccess: () => showToast({ tone: "success", message: text.keptPlan }),
            })
          }
        >
          {text.keepPlan}
        </Button>
      )}
      {price && !isCurrent && isComingSoon && (
        <Button variant="secondary" disabled>
          {text.comingSoon}
        </Button>
      )}
      {price && !isCurrent && !isComingSoon && (
        <Button
          variant={hasSubscription ? "secondary" : "primary"}
          isLoading={checkout.isPending || change.isPending}
          onClick={() =>
            hasSubscription
              ? change.mutate(price.id, {
                  onSuccess: (result) =>
                    showToast({
                      tone: "success",
                      message: result.applies === "now" ? text.changedNow : text.changedLater,
                    }),
                })
              : checkout.buy({ plan_price_id: price.id })
          }
        >
          {hasSubscription ? text.switchTo : text.choose}
        </Button>
      )}
      {checkout.error ? <ErrorAlert error={checkout.error} onDismiss={checkout.reset} /> : null}
      {change.error && <ErrorAlert error={change.error} onDismiss={() => change.reset()} />}
    </Card>
  );
}

function Packs({ packs, isUnlimited }: { packs: CreditPackRead[]; isUnlimited: boolean }) {
  const text = useMessages().billing;
  const { locale } = useLocale();
  const checkout = useCheckoutLauncher();
  const available = packs.filter((pack) => pack.is_available);
  if (available.length === 0 || isUnlimited) {
    return null;
  }
  return (
    <section aria-labelledby="credits" id="credits" className="flex scroll-mt-16 flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 id="credits" className="text-lg font-semibold">
          {text.packsTitle}
        </h2>
        <p className="text-sm text-muted-strong">{text.packsIntro}</p>
      </div>
      <ul className="grid gap-3 sm:grid-cols-2">
        {available.map((pack) => (
          <li key={pack.id}>
            <Card className="flex items-center justify-between gap-3 p-4">
              <div className="flex flex-col gap-1">
                <Credits value={pack.credits} size="lg" />
                <span className="text-xs text-muted">
                  {formatPlanPrice(pack.amount_usd, pack.currency, locale)}
                </span>
              </div>
              <Button
                variant="primary"
                isLoading={checkout.isPending}
                onClick={() => checkout.buy({ credit_pack_id: pack.id })}
              >
                {text.buy}
              </Button>
            </Card>
          </li>
        ))}
      </ul>
      {checkout.error ? <ErrorAlert error={checkout.error} onDismiss={checkout.reset} /> : null}
    </section>
  );
}

function Payments({ catalog }: { catalog: CatalogRead }) {
  const text = useMessages().billing;
  const { locale } = useLocale();
  const transactions = useTransactions();
  return (
    <section aria-labelledby="payments" className="flex flex-col gap-3">
      <h2 id="payments" className="text-lg font-semibold">
        {text.paymentsTitle}
      </h2>
      {transactions.error && <ErrorAlert error={transactions.error} />}
      {transactions.data?.length === 0 && <p className="text-sm text-muted">{text.noPayments}</p>}
      {transactions.data && transactions.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr className="border-b border-divider">
                <th scope="col" className="py-2 pr-3 font-medium">
                  {text.date}
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  {text.item}
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  {text.amount}
                </th>
                <th scope="col" className="py-2 pr-3 font-medium">
                  {text.status}
                </th>
                <th scope="col" className="py-2 font-medium">
                  <span className="sr-only">{text.invoice}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {transactions.data.map((item) => (
                <tr key={item.id} className="border-b border-divider">
                  <td className="py-2 pr-3 text-muted-strong">
                    {formatDate(item.billed_at, locale)}
                  </td>
                  <td className="py-2 pr-3">
                    {item.kind === "credit_pack" && item.credits !== null ? (
                      <Credits value={item.credits} size="sm" />
                    ) : (
                      text.planPayment(
                        // M52: the plan's name, not its code ("Creator", not "creator").
                        localized(
                          catalog.plans.find((plan) => plan.code === item.plan_code)?.name,
                          locale,
                        ) ||
                          (item.plan_code ?? ""),
                      )
                    )}
                  </td>
                  <td className="timecode py-2 pr-3">
                    {formatPlanPrice(item.amount_usd, item.currency, locale)}
                  </td>
                  <td className="py-2 pr-3 text-xs">{text.transactionStates[item.status]}</td>
                  <td className="py-2 text-right">
                    {item.invoice_url && (
                      <a
                        href={mediaUrl(item.invoice_url)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className={INLINE_LINK_CLASSES}
                      >
                        {text.invoice}
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function CreditHistory() {
  const messages = useMessages();
  const text = messages.billing;
  const { locale } = useLocale();
  const entries = useCreditEntries();
  return (
    <section aria-labelledby="credit-history" className="flex flex-col gap-3">
      <h2 id="credit-history" className="text-lg font-semibold">
        {text.historyTitle}
      </h2>
      {entries.error && <ErrorAlert error={entries.error} />}
      {entries.data?.length === 0 && <p className="text-sm text-muted">{text.noHistory}</p>}
      {entries.data && entries.data.length > 0 && (
        <ul className="flex flex-col divide-y divide-divider text-sm">
          {entries.data.map((entry) => (
            <li key={entry.id} className="flex items-center justify-between gap-3 py-2">
              <span className="flex min-w-0 flex-col">
                <span>{text.entryKinds[entry.kind]}</span>
                <span className="text-xs text-muted">
                  {formatDate(entry.created_at, locale)} ·{" "}
                  {entry.bucket === "monthly" ? messages.credits.monthly : messages.credits.lasting}
                </span>
              </span>
              <span className={entry.delta < 0 ? "text-muted-strong" : "text-success-strong"}>
                {entry.delta > 0 ? "+" : ""}
                <Credits value={entry.delta} size="sm" />
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
