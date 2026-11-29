"use client";

import Link from "next/link";
import { createContext, useContext, type ReactNode } from "react";

import { requestSignInModal } from "@/components/sign-in-page";
import { useMessages } from "@/i18n/locale-provider";
import type { GiftOfferRead } from "@/lib/api-client";
import { REQUEST_ACCESS_HREF } from "@/lib/public-pages";
import { routes } from "@/lib/routes";

interface PublicHint {
  hasSession: boolean;
  /** M47: anyone may make an account (`open_signups`, read on the server). */
  isSignupOpen: boolean;
  /** M47: the launch gift the landing's band shows. */
  gift: GiftOfferRead | null;
}

const SessionHintContext = createContext<PublicHint>({
  hasSession: false,
  isSignupOpen: false,
  gift: null,
});

/** M46: whether the browser sent a session cookie (read on the server). A hint only: the
 * studio checks the session itself. M47: also whether sign-up is open, and the launch gift. */
export function SessionHintProvider({
  hasSession,
  isSignupOpen = false,
  gift = null,
  children,
}: {
  hasSession: boolean;
  isSignupOpen?: boolean;
  gift?: GiftOfferRead | null;
  children: ReactNode;
}) {
  return (
    <SessionHintContext value={{ hasSession, isSignupOpen, gift }}>{children}</SessionHintContext>
  );
}

export function useHasSession(): boolean {
  return useContext(SessionHintContext).hasSession;
}

/** M47: whether anyone may make an account now. */
export function useIsSignupOpen(): boolean {
  return useContext(SessionHintContext).isSignupOpen;
}

/** M47: the launch gift with slots left while sign-up is open, else null. */
export function usePublicGift(): GiftOfferRead | null {
  const { isSignupOpen, gift } = useContext(SessionHintContext);
  if (!isSignupOpen || !gift || (gift.remaining !== null && gift.remaining <= 0)) {
    return null;
  }
  return gift;
}

export const SIGN_UP_HREF = "/sign-in";

/** The public pages' main call to action: "Open studio" for a visitor with a session; while
 * sign-up is open (M47) "Start free", the sign-in card; otherwise "Request access" (the
 * landing's form, or the landing from another page). */
export function useAccessCta(isLanding: boolean): {
  href: string;
  label: string;
  isSignUp: boolean;
} {
  const messages = useMessages();
  const { hasSession, isSignupOpen } = useContext(SessionHintContext);
  if (hasSession) {
    return { href: routes.home, label: messages.landing.openStudio, isSignUp: false };
  }
  if (isSignupOpen) {
    return { href: SIGN_UP_HREF, label: messages.landing.open.startFree, isSignUp: true };
  }
  return {
    href: isLanding ? "#request-access" : REQUEST_ACCESS_HREF,
    label: messages.landing.requestAccess,
    isSignUp: false,
  };
}

/** The call to action as a link: "Start free" opens the sign-in card as a modal over the
 * page (M40's intercepting route), the others are plain links. */
export function AccessCtaLink({
  isLanding,
  className,
  children,
}: {
  isLanding: boolean;
  className: string;
  children?: ReactNode;
}) {
  const cta = useAccessCta(isLanding);
  if (cta.isSignUp) {
    return (
      <Link href={cta.href} onClick={requestSignInModal} className={className}>
        {cta.label}
        {children}
      </Link>
    );
  }
  return (
    <a href={cta.href} className={className}>
      {cta.label}
      {children}
    </a>
  );
}
