"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";

import { BrandTile, LogoSting } from "@/components/brand";
import { IllustratedLabel } from "@/components/landing/illustrated";
import { LanguageSwitcher } from "@/components/language-switcher";
import { FOCUS_RING, buttonClasses } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { Zoe } from "@/components/zoe";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";
import { SIGN_IN_ILLUSTRATION } from "@/lib/landing-ideas";
import { parseLastSignIn, type LastSignIn } from "@/lib/last-sign-in";

/** This browser's last sign-in ("Last used"), read after hydration. */
export function useLastSignIn(): LastSignIn | null {
  const [lastSignIn, setLastSignIn] = useState<LastSignIn | null>(null);
  useEffect(() => {
    // The cookie is only readable in the browser; reading it here keeps the first render
    // equal to the server's.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLastSignIn(parseLastSignIn(document.cookie));
  }, []);
  return lastSignIn;
}

/**
 * The card's left half (hidden under 768 px): one of the landing's pictures (a storyboard frame
 * made in Zoetale) with its "Made with Zoetale" label, and the logo sting and tagline on a dark scrim. Decorative.
 */
function MediaPanel() {
  const messages = useMessages();
  return (
    <div
      aria-hidden="true"
      className="relative hidden min-h-[30rem] overflow-hidden rounded-control bg-media md:block"
    >
      <Image
        src={SIGN_IN_ILLUSTRATION}
        alt=""
        fill
        sizes="(min-width: 768px) 440px, 0px"
        className="object-cover"
      />
      <IllustratedLabel className="absolute top-3 left-3" />
      <div className="absolute inset-x-0 bottom-0 bg-linear-to-t from-media/90 via-media/60 to-transparent flex flex-col items-start gap-4 px-8 pt-24 pb-8 text-media-foreground">
        <LogoSting size="lg" />
        <p className="font-display text-xl leading-snug font-semibold tracking-[-0.02em] text-media-foreground">
          {messages.app.tagline}
        </p>
      </div>
    </div>
  );
}

/**
 * The sign-in card: an illustration on the left, `children` on the right (`md` and up); under
 * 768 px the illustration is hidden and the card fills the screen as a sheet. Without `onClose` (and
 * `closeHref`) it has no close button.
 */
export function SignInCard({
  onClose,
  closeHref,
  children,
}: {
  onClose?: () => void;
  closeHref?: string;
  children: ReactNode;
}) {
  const messages = useMessages();
  const closeClasses = `absolute top-3 right-3 inline-flex size-9 items-center justify-center rounded-control text-muted transition-colors hover:bg-surface-subtle hover:text-foreground motion-reduce:transition-none ${FOCUS_RING}`;
  return (
    <div className="relative grid min-h-dvh w-full bg-surface md:min-h-0 md:max-w-[56rem] md:grid-cols-2 md:gap-2 md:rounded-card md:border md:border-border-strong/60 md:p-2 md:shadow-high">
      <MediaPanel />
      <div className="flex flex-col justify-center gap-6 px-6 pt-16 pb-10 sm:px-10 md:px-8 md:py-10">
        {children}
        <div className="flex justify-end">
          <LanguageSwitcher />
        </div>
      </div>
      {onClose && (
        <button
          type="button"
          onClick={onClose}
          aria-label={messages.common.close}
          title={messages.common.close}
          className={closeClasses}
        >
          <Icon name="close" className="size-4" />
        </button>
      )}
      {!onClose && closeHref && (
        <Link
          href={closeHref}
          aria-label={messages.common.close}
          title={messages.common.close}
          className={closeClasses}
        >
          <Icon name="close" className="size-4" />
        </Link>
      )}
    </div>
  );
}

/** The card's heading block: the gradient app-icon tile (M45: or Zoe saying hello, in its
 * place, so she is never beside the logo), the title, and a line under it. */
export function SignInHeading({
  id,
  title,
  intro,
  hasZoe = false,
}: {
  id: string;
  title: string;
  intro?: string;
  hasZoe?: boolean;
}) {
  return (
    <div className="flex flex-col gap-4">
      {hasZoe ? <Zoe pose="hello" size={72} className="-ml-2" /> : <BrandTile />}
      <div className="flex flex-col gap-1.5">
        <h1
          id={id}
          className="font-display text-2xl leading-tight font-semibold tracking-[-0.02em]"
        >
          {title}
        </h1>
        {intro && <p className="text-sm leading-6 text-muted-strong">{intro}</p>}
      </div>
    </div>
  );
}

const OPTION_CLASSES = `${buttonClasses("secondary", "lg")} relative w-full gap-3`;

function GoogleLogo() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="size-[18px] shrink-0">
      <path
        fill="#4285F4"
        d="M23.5 12.27c0-.85-.08-1.67-.22-2.45H12v4.63h6.45a5.52 5.52 0 0 1-2.4 3.62v3h3.88c2.27-2.09 3.57-5.17 3.57-8.8z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.24 0 5.96-1.07 7.94-2.9l-3.88-3.02c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.71-4.95H1.28v3.1A12 12 0 0 0 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.29 14.28a7.2 7.2 0 0 1 0-4.56v-3.1H1.28a12 12 0 0 0 0 10.76l4.01-3.1z"
      />
      <path
        fill="#EA4335"
        d="M12 4.77c1.76 0 3.34.61 4.59 1.8l3.44-3.44A11.98 11.98 0 0 0 1.28 6.62l4.01 3.1C6.23 6.88 8.88 4.77 12 4.77z"
      />
    </svg>
  );
}

function AppleLogo() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="size-[18px] shrink-0"
      fill="currentColor"
    >
      <path d="M16.37 12.74c-.02-2.3 1.88-3.4 1.96-3.46-1.07-1.56-2.73-1.78-3.32-1.8-1.41-.14-2.76.83-3.48.83-.72 0-1.82-.81-3-.79-1.54.02-2.96.9-3.76 2.28-1.6 2.78-.41 6.9 1.15 9.15.76 1.1 1.67 2.34 2.86 2.3 1.15-.05 1.58-.74 2.97-.74 1.38 0 1.77.74 2.98.72 1.23-.02 2.01-1.12 2.76-2.23.87-1.28 1.23-2.52 1.25-2.58-.03-.01-2.4-.92-2.42-3.66zM14.1 6c.63-.77 1.06-1.83.94-2.9-.91.04-2.02.61-2.67 1.37-.58.67-1.1 1.76-.96 2.8 1.02.08 2.06-.52 2.69-1.27z" />
    </svg>
  );
}

/** A way in that is not built yet: focusable but `aria-disabled`, with a "Soon" badge and a
 * tooltip on hover and focus. */
function SoonOption({ label, tip, icon }: { label: string; tip: string; icon: ReactNode }) {
  const messages = useMessages();
  const tipId = useId();
  return (
    <span className="group/soon relative block">
      <button
        type="button"
        aria-disabled="true"
        aria-describedby={tipId}
        onClick={(event) => event.preventDefault()}
        className={`${OPTION_CLASSES} cursor-not-allowed opacity-55`}
      >
        {icon}
        <span>{label}</span>
        <span className="absolute right-3 rounded-pill bg-surface-subtle px-2 py-0.5 text-2xs font-medium text-muted-strong ring-1 ring-border-strong/60 ring-inset">
          {messages.auth.soon}
        </span>
      </button>
      <span
        id={tipId}
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-2 hidden -translate-x-1/2 rounded-control border border-border bg-surface-raised px-3 py-1.5 text-xs whitespace-nowrap text-muted-strong shadow-mid group-focus-within/soon:block group-hover/soon:block"
      >
        {tip}
      </span>
    </span>
  );
}

function SoonIcon({ name }: { name: IconName }) {
  return <Icon name={name} className="size-[18px] shrink-0" />;
}

/**
 * The ways in: Google (with "Last used" and the email when this browser signed in with it
 * last), Apple and email (not built yet), and the consent line.
 */
export function SignInOptions({
  googleHref,
  isGoogleEnabled,
  isAppleShown = true,
  isEmailShown = true,
}: {
  googleHref: string;
  isGoogleEnabled: boolean;
  /** M43: the `apple_sign_in` and `email_sign_in` flags (both still "Soon"). */
  isAppleShown?: boolean;
  isEmailShown?: boolean;
}) {
  const text = useMessages().auth;
  const lastSignIn = useLastSignIn();
  const isLastUsed = lastSignIn?.method === "google";
  return (
    <div className="flex flex-col gap-3">
      {isGoogleEnabled ? (
        <a href={googleHref} className={`${OPTION_CLASSES} ${isLastUsed ? "min-h-14" : ""}`}>
          <GoogleLogo />
          <span className="flex min-w-0 flex-col items-start leading-tight">
            <span>{text.continueGoogle}</span>
            {isLastUsed && (
              <span className="max-w-full truncate text-xs font-normal text-muted">
                {lastSignIn.email}
              </span>
            )}
          </span>
          {isLastUsed && (
            <span className="absolute -top-2.5 right-3 rounded-pill bg-primary-soft px-2 py-0.5 text-2xs font-medium text-primary-ink ring-1 ring-primary/30 ring-inset">
              {text.lastUsed}
            </span>
          )}
        </a>
      ) : (
        <p className="rounded-control bg-accent-surface px-3 py-2 text-sm text-accent-strong">
          {text.googleUnavailable}
        </p>
      )}
      {isAppleShown && (
        <SoonOption label={text.continueApple} tip={text.appleSoon} icon={<AppleLogo />} />
      )}
      {isEmailShown && (
        <>
          <div className="flex items-center gap-3 py-1 text-xs text-muted" role="separator">
            <span aria-hidden="true" className="h-px flex-1 bg-divider" />
            {text.or}
            <span aria-hidden="true" className="h-px flex-1 bg-divider" />
          </div>
          <SoonOption
            label={text.continueEmail}
            tip={text.emailSoon}
            icon={<SoonIcon name="mail" />}
          />
        </>
      )}
      <p className="pt-2 text-xs leading-5 text-muted">
        {text.consent.before}
        <Link
          href="/terms"
          className={`rounded-sm text-muted-strong underline underline-offset-2 hover:text-foreground ${FOCUS_RING}`}
        >
          {text.consent.terms}
        </Link>
        {text.consent.middle}
        <Link
          href="/privacy"
          className={`rounded-sm text-muted-strong underline underline-offset-2 hover:text-foreground ${FOCUS_RING}`}
        >
          {text.consent.privacy}
        </Link>
        {text.consent.after}
      </p>
    </div>
  );
}

/**
 * Where the card sits: `modal` over the page it was opened from (a dimmed, blurred backdrop;
 * focus kept inside; Escape and the backdrop close it), or `page`, centred on the page's
 * ground (a direct visit or reload). `isCovering` puts the page over whatever the app shows
 * under it (an intercepted `/sign-in` that was not opened as a modal). `below` (the
 * development sign-in) sits under the card.
 */
export function SignInScreen({
  variant,
  titleId,
  onClose,
  card,
  below,
  isCovering = false,
}: {
  variant: "modal" | "page";
  isCovering?: boolean;
  titleId: string;
  onClose: () => void;
  card: ReactNode;
  below?: ReactNode;
}) {
  const dialogRef = useRef<HTMLDivElement>(null);
  useModalFocus({
    isOpen: variant === "modal",
    containerRef: dialogRef,
    initialFocusRef: dialogRef as RefObject<HTMLElement | null>,
    onEscape: onClose,
  });
  const content = (
    <div
      className="relative flex min-h-full w-full flex-col items-center justify-center md:min-h-dvh md:gap-4 md:p-6"
      onClick={(event) => {
        // A click on the dimmed space around the card closes the modal.
        if (variant === "modal" && event.target === event.currentTarget) onClose();
      }}
    >
      {card}
      {below && <div className="w-full px-4 py-6 md:max-w-[56rem] md:px-0 md:py-0">{below}</div>}
    </div>
  );
  if (variant === "modal") {
    return (
      <div className="fixed inset-0 z-50 overflow-y-auto">
        <div aria-hidden="true" className="fixed inset-0 bg-overlay/60 backdrop-blur-sm" />
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          tabIndex={-1}
          className="relative min-h-full focus:outline-none motion-safe:animate-rise"
        >
          {content}
        </div>
      </div>
    );
  }
  const page = (
    <>
      <div className="relative flex flex-1 flex-col">{content}</div>
    </>
  );
  if (isCovering) {
    return (
      <div className="fixed inset-0 z-50 flex flex-col overflow-y-auto bg-background">{page}</div>
    );
  }
  return (
    <main
      id="main"
      tabIndex={-1}
      className="relative flex min-h-dvh flex-1 flex-col bg-background focus:outline-none"
    >
      {page}
    </main>
  );
}
