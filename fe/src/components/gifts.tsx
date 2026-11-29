"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Credits } from "@/components/credits";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { PanelDialog } from "@/components/ui/panel-dialog";
import { Zoe } from "@/components/zoe";
import { useAvailableGift, useCatalog, useClaimGift, useRedeemGift } from "@/hooks/use-billing";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  ApiError,
  readCsrfToken,
  type GiftClaimResult,
  type GiftOfferRead,
} from "@/lib/api-client";
import { localized } from "@/lib/billing";
import { videoMinutes } from "@/lib/credits";
import { GIFT_LATER_KEY, giftCodeFrom, isPostponed, laterValue } from "@/lib/gifts";

function readLater(): string | null {
  try {
    return window.localStorage.getItem(GIFT_LATER_KEY);
  } catch {
    return null;
  }
}

function writeLater(value: string): void {
  try {
    window.localStorage.setItem(GIFT_LATER_KEY, value);
  } catch {
    // Without storage (a private window), "Later" lasts until the page is reloaded.
  }
}

function csrfToken(): string | null {
  return typeof document === "undefined" ? null : readCsrfToken(document.cookie);
}

function isAllTaken(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.code === "gift_unavailable" &&
    error.details.reason === "gift_all_taken"
  );
}

/** "250 credits added: ≈ N min of video", after a claim or a redeemed code. */
function AddedState({ result, onClose }: { result: GiftClaimResult; onClose: () => void }) {
  const text = useMessages().gifts;
  const catalog = useCatalog();
  const perMinute = catalog.data?.credits_per_video_minute ?? 0;
  const minutes = videoMinutes(result.credits, perMinute);
  // Under a minute: seconds, in steps of 10 (a small gift still says what it buys).
  const seconds = perMinute > 0 ? Math.floor(((result.credits / perMinute) * 60) / 10) * 10 : 0;
  return (
    <div className="flex flex-col items-center gap-4 text-center text-sm">
      <Zoe pose="happy" size={112} />
      <Credits value={result.credits} size="lg" />
      {minutes > 0 ? (
        <p className="text-muted-strong">{text.addedBody(minutes)}</p>
      ) : (
        seconds > 0 && <p className="text-muted-strong">{text.addedBodySeconds(seconds)}</p>
      )}
      <Button variant="primary" onClick={onClose} className="self-stretch sm:self-center">
        {text.close}
      </Button>
    </div>
  );
}

/**
 * M47: the pop-up that offers the launch gift (a `first_n` gift) once per sign-in: Accept
 * adds its credits, Later holds it back until the next sign-in. When the last place went
 * meanwhile it says so kindly. Also opens the redeem dialog for `?gift=CODE`.
 */
export function GiftOffer() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const linkCode = giftCodeFrom(params);
  const [laterStored, setLaterStored] = useState<string | null>(() =>
    typeof window === "undefined" ? null : readLater(),
  );
  const [isDismissed, setIsDismissed] = useState(false);
  const available = useAvailableGift(linkCode === null);
  // The gift stays the one first offered: after Accept the server offers none any more, and
  // the pop-up must still show what was added (or that the last place went).
  const [offered, setOffered] = useState<GiftOfferRead | null>(null);
  const fetched = available.data?.gift ?? null;
  if (fetched && offered === null) {
    setOffered(fetched);
  }
  const gift = offered ?? fetched;

  const closeLink = () => {
    const next = new URLSearchParams(params.toString());
    next.delete("gift");
    const query = next.toString();
    router.replace(query ? `${pathname}?${query}` : pathname);
  };

  if (linkCode !== null) {
    return <RedeemGiftDialog initialCode={linkCode} onClose={closeLink} />;
  }
  if (!gift || isDismissed || isPostponed(laterStored, gift.id, csrfToken())) {
    return null;
  }
  const later = () => {
    const value = laterValue(gift.id, csrfToken());
    writeLater(value);
    setLaterStored(value);
  };
  return <GiftOfferDialog gift={gift} onLater={later} onClose={() => setIsDismissed(true)} />;
}

export function GiftOfferDialog({
  gift,
  onLater,
  onClose,
}: {
  gift: GiftOfferRead;
  onLater: () => void;
  onClose: () => void;
}) {
  const messages = useMessages();
  const text = messages.gifts;
  const { locale } = useLocale();
  const claim = useClaimGift();
  const isTaken = isAllTaken(claim.error);

  if (claim.data) {
    return (
      <PanelDialog title={text.addedTitle} onClose={onClose} widthClassName="max-w-md">
        <AddedState result={claim.data} onClose={onClose} />
      </PanelDialog>
    );
  }
  if (isTaken) {
    return (
      <PanelDialog title={text.allTakenTitle} onClose={onClose} widthClassName="max-w-md">
        <div className="flex flex-col items-center gap-4 text-center text-sm">
          <Zoe pose="idle" size={96} />
          <p className="text-muted-strong">{text.allTakenBody}</p>
          <Button onClick={onClose} className="self-stretch sm:self-center">
            {text.close}
          </Button>
        </div>
      </PanelDialog>
    );
  }
  return (
    <PanelDialog title={text.offerTitle} onClose={onLater} widthClassName="max-w-md">
      <div className="flex flex-col items-center gap-4 text-center text-sm">
        <Zoe pose="happy" size={128} />
        <p className="text-base font-medium">{localized(gift.name, locale)}</p>
        <Credits value={gift.credits} size="lg" />
        {gift.max_claims !== null && gift.remaining !== null && (
          <p className="text-muted-strong">{text.offerFirst(gift.max_claims, gift.remaining)}</p>
        )}
        {claim.error && !isTaken && (
          <div className="self-stretch text-left">
            <ErrorAlert error={claim.error} onDismiss={() => claim.reset()} />
          </div>
        )}
        <div className="flex flex-wrap justify-center gap-2 self-stretch sm:self-center">
          <Button onClick={onLater} disabled={claim.isPending}>
            {text.later}
          </Button>
          <Button
            variant="primary"
            isLoading={claim.isPending}
            onClick={() => claim.mutate(gift.id)}
          >
            {claim.isPending ? text.accepting : text.accept}
          </Button>
        </div>
      </div>
    </PanelDialog>
  );
}

/** M47: "Redeem a gift code": the code, then the credits it added. */
export function RedeemGiftDialog({
  initialCode = "",
  onClose,
}: {
  initialCode?: string;
  onClose: () => void;
}) {
  const text = useMessages().gifts;
  const redeem = useRedeemGift();
  const [code, setCode] = useState(initialCode);

  function submit(event: FormEvent) {
    event.preventDefault();
    redeem.mutate(code.trim());
  }

  if (redeem.data) {
    return (
      <PanelDialog title={text.addedTitle} onClose={onClose} widthClassName="max-w-md">
        <AddedState result={redeem.data} onClose={onClose} />
      </PanelDialog>
    );
  }
  return (
    <PanelDialog
      title={text.redeem}
      intro={text.redeemIntro}
      onClose={onClose}
      widthClassName="max-w-md"
    >
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label={text.code}>
          {(props) => (
            <input
              {...props}
              value={code}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              maxLength={32}
              onChange={(event) => setCode(event.target.value.toUpperCase())}
              className={`${INPUT_CLASSES} font-mono tracking-wide`}
            />
          )}
        </Field>
        {redeem.error && <ErrorAlert error={redeem.error} onDismiss={() => redeem.reset()} />}
        <div className="flex justify-end">
          <Button
            type="submit"
            variant="primary"
            isLoading={redeem.isPending}
            disabled={code.trim().length < 3}
          >
            {redeem.isPending ? text.redeeming : text.submit}
          </Button>
        </div>
      </form>
    </PanelDialog>
  );
}

/** M47: a button that opens the redeem dialog (Plan & billing, the credits panel). */
export function RedeemGiftButton({
  variant = "secondary",
  size = "sm",
  onOpen,
}: {
  variant?: "primary" | "secondary" | "ghost";
  size?: "sm" | "md";
  onOpen?: () => void;
}) {
  const text = useMessages().gifts;
  const [isOpen, setIsOpen] = useState(false);
  return (
    <>
      <Button
        variant={variant}
        size={size}
        onClick={() => {
          onOpen?.();
          setIsOpen(true);
        }}
      >
        {text.redeem}
      </Button>
      {isOpen && <RedeemGiftDialog onClose={() => setIsOpen(false)} />}
    </>
  );
}
