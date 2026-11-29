"use client";

import Link from "next/link";

import { Credits } from "@/components/credits";
import { PageHeader, pageClasses } from "@/components/page-header";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { Zoe } from "@/components/zoe";
import { useCatalog, useCheckout, useCompleteFakeCheckout } from "@/hooks/use-billing";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { ApiError, type FakeCheckoutOutcome } from "@/lib/api-client";
import { formatPlanPrice, localized } from "@/lib/billing";
import { routes } from "@/lib/routes";

const FAKE_OUTCOMES: FakeCheckoutOutcome[] = ["succeeds", "declined", "needs_verification"];

/** M42: where a checkout lands. The fake provider shows its three outcomes; after Paddle's
 * overlay the page waits (polling) until the webhook has completed or failed the session. */
export function CheckoutPage({ sessionId }: { sessionId: string }) {
  const messages = useMessages();
  const text = messages.billing.checkout;
  const { locale } = useLocale();
  const checkout = useCheckout(sessionId);
  const catalog = useCatalog();
  const complete = useCompleteFakeCheckout(sessionId);
  const data = checkout.data;
  const isFake = catalog.data?.provider === "fake";
  const outcomeLabel: Record<FakeCheckoutOutcome, string> = {
    succeeds: text.fakeSucceed,
    declined: text.fakeDecline,
    needs_verification: text.fakeVerify,
  };
  const isMissing = checkout.error instanceof ApiError && checkout.error.status === 404;

  return (
    <main id="main" tabIndex={-1} className={pageClasses("narrow")}>
      <PageHeader title={text.title} />
      {isMissing ? (
        <Alert tone="error">{text.notFound}</Alert>
      ) : (
        checkout.error && <ErrorAlert error={checkout.error} />
      )}
      {!data && !checkout.error && <Spinner />}
      {data && (
        <Card className="flex flex-col gap-4 p-5">
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            <dt className="text-muted">
              {data.plan_code ? text.plan(localized(data.plan_name, locale)) : text.pack}
            </dt>
            <dd>{data.credits !== null && <Credits value={data.credits} />}</dd>
            <dt className="text-muted">
              {text.price(formatPlanPrice(data.amount_usd, data.currency, locale))}
            </dt>
            <dd className="text-xs text-muted">
              {data.coupon_code &&
                data.list_amount_usd !== null &&
                data.list_amount_usd !== undefined &&
                data.list_amount_usd !== data.amount_usd && (
                  <>
                    <span className="timecode">{data.coupon_code}</span>
                    {" · "}
                    {text.listPrice(formatPlanPrice(data.list_amount_usd, data.currency, locale))}
                  </>
                )}
            </dd>
          </dl>
          {data.status === "open" && isFake && (
            <div className="flex flex-col gap-3 border-t border-divider pt-4">
              <div>
                <h2 className="font-semibold">{text.fakeTitle}</h2>
                <p className="text-sm text-muted-strong">{text.fakeIntro}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                {FAKE_OUTCOMES.map((outcome) => (
                  <Button
                    key={outcome}
                    variant={outcome === "succeeds" ? "primary" : "secondary"}
                    isLoading={complete.isPending && complete.variables === outcome}
                    disabled={complete.isPending}
                    onClick={() => complete.mutate(outcome)}
                  >
                    {outcomeLabel[outcome]}
                  </Button>
                ))}
              </div>
              {complete.error && (
                <ErrorAlert error={complete.error} onDismiss={() => complete.reset()} />
              )}
            </div>
          )}
          {data.status === "open" && !isFake && (
            <p role="status" className="flex items-center gap-2 text-sm text-muted-strong">
              <Spinner />
              {text.waiting}
            </p>
          )}
          {data.status === "completed" && (
            <div className="flex items-center gap-4">
              <Zoe pose="happy" size={72} />
              <div className="min-w-0 flex-1">
                <Alert tone="success">{text.completed}</Alert>
              </div>
            </div>
          )}
          {data.status === "failed" && <Alert tone="error">{text.failed}</Alert>}
        </Card>
      )}
      <Link href={routes.billing} className={`${buttonClasses("secondary")} self-start`}>
        {text.back}
      </Link>
    </main>
  );
}
