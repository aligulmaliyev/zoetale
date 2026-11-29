"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { SignInCard, SignInHeading, SignInOptions, SignInScreen } from "@/components/sign-in-card";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useAuthConfig, useConfirmAge, useDevLogin } from "@/hooks/use-auth";
import { useMessages } from "@/i18n/locale-provider";
import { googleSignInUrl } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/** Only same-app paths are followed after signing in (never another site); anything else,
 * and no `next` at all, goes to the studio's home (M46: `/app`). */
export function safeNextPath(next: string | null): string {
  const isSafe =
    next !== null &&
    next.startsWith("/") &&
    !next.startsWith("//") &&
    !next.includes("\\") &&
    !/[\u0000-\u001f\u007f]/.test(next);
  return isSafe ? next : routes.home;
}

// The landing header's "Sign in" marks that the next `/sign-in` it opens is a modal over the
// landing (closed with the browser's Back). Any other way to `/sign-in` inside the app (the
// gate sending a signed-out visitor there) shows the page instead, closed to `/`.
let isModalRequested = false;

/** Called by the landing header's "Sign in" link. */
export function requestSignInModal(): void {
  isModalRequested = true;
}

function takeModalRequest(): boolean {
  const wasRequested = isModalRequested;
  isModalRequested = false;
  return wasRequested;
}

/** The development email sign-in, under the card (only when the server offers it). */
function DevSignIn({ next, invite }: { next: string; invite: string | null }) {
  const text = useMessages().auth;
  const router = useRouter();
  const devLogin = useDevLogin();
  const [email, setEmail] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    devLogin.mutate(
      { email: email.trim(), invite },
      {
        onSuccess: (me) =>
          router.replace(
            me.is_age_confirmed ? next : `/confirm-age?next=${encodeURIComponent(next)}`,
          ),
      },
    );
  }

  return (
    <section
      aria-labelledby="dev-sign-in-heading"
      className="rounded-card border border-dashed border-border-strong bg-surface p-4"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 id="dev-sign-in-heading" className="text-sm font-semibold">
            {text.devTitle}
          </h2>
          <p className="mt-1 text-xs leading-5 text-muted-strong">{text.devHint}</p>
        </div>
        <Badge tone="neutral">{text.developmentLabel}</Badge>
      </div>
      <form onSubmit={submit} className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-end">
        <div className="min-w-0 flex-1">
          <Field label={text.email}>
            {(props) => (
              <input
                {...props}
                type="email"
                value={email}
                autoComplete="email"
                onChange={(event) => setEmail(event.target.value)}
                className={INPUT_CLASSES}
              />
            )}
          </Field>
        </div>
        <Button type="submit" isLoading={devLogin.isPending} disabled={email.trim() === ""}>
          {devLogin.isPending ? text.signingIn : text.devSubmit}
        </Button>
      </form>
      {devLogin.error && (
        <div className="mt-3">
          <ErrorAlert error={devLogin.error} onDismiss={() => devLogin.reset()} />
        </div>
      )}
    </section>
  );
}

/**
 * The studio's sign-in: the card with Google, Apple and email (soon), and the consent line.
 * `isIntercepted`: rendered by the `@modal` slot (a soft navigation to `/sign-in`); it is a
 * modal only when the landing header asked for one.
 */
export function SignInPage({ isIntercepted = false }: { isIntercepted?: boolean }) {
  const text = useMessages().auth;
  const params = useSearchParams();
  const router = useRouter();
  const config = useAuthConfig();
  const titleId = useId();
  const [isModal] = useState(() => isIntercepted && takeModalRequest());
  const error = params.get("error");
  const next = safeNextPath(params.get("next"));
  const invite = params.get("invite")?.trim().slice(0, 64) || null;
  const isAccessDenied = error === "not_allowed" || error === "forbidden";
  const close = isModal ? () => router.back() : () => router.push("/");

  return (
    <SignInScreen
      variant={isModal ? "modal" : "page"}
      isCovering={isIntercepted && !isModal}
      titleId={titleId}
      onClose={close}
      card={
        <SignInCard onClose={close}>
          <SignInHeading
            id={titleId}
            title={text.welcome}
            intro={config.data?.is_signup_open ? text.signInIntroOpen : text.signInIntro}
            hasZoe
          />
          {invite && !error && <Alert tone="info">{text.inviteReady}</Alert>}
          {error && (
            <Alert tone="error">
              {text.errors[error] ?? text.errors.forbidden}
              {isAccessDenied && !config.data?.is_signup_open && (
                <p className="mt-2 font-medium">{text.inviteOnly}</p>
              )}
            </Alert>
          )}
          <SignInOptions
            googleHref={googleSignInUrl(invite, params.get("next") ? next : null)}
            isGoogleEnabled={config.data?.is_google_enabled !== false}
            isAppleShown={config.data?.is_apple_sign_in_shown !== false}
            isEmailShown={config.data?.is_email_sign_in_shown !== false}
          />
          {config.error && <ErrorAlert error={config.error} />}
        </SignInCard>
      }
      below={
        config.data?.is_dev_login_enabled ? <DevSignIn next={next} invite={invite} /> : undefined
      }
    />
  );
}

/** "I am 18 or older", in the same card as the sign-in. */
export function ConfirmAgePage() {
  const text = useMessages().auth;
  const params = useSearchParams();
  const router = useRouter();
  const confirm = useConfirmAge();
  const titleId = useId();
  const [isChecked, setIsChecked] = useState(false);
  const next = safeNextPath(params.get("next"));

  return (
    <SignInScreen
      variant="page"
      titleId={titleId}
      onClose={() => undefined}
      card={
        <SignInCard>
          <SignInHeading id={titleId} title={text.ageTitle} intro={text.ageIntro} />
          <label className="flex items-start gap-3 text-sm leading-6">
            <input
              type="checkbox"
              checked={isChecked}
              onChange={(event) => setIsChecked(event.target.checked)}
              className="mt-1 size-4 shrink-0 accent-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            />
            {text.ageCheckbox}
          </label>
          <Button
            variant="primary"
            size="lg"
            disabled={!isChecked}
            isLoading={confirm.isPending}
            onClick={() => confirm.mutate(undefined, { onSuccess: () => router.replace(next) })}
          >
            {text.ageSubmit}
          </Button>
          {confirm.error && <ErrorAlert error={confirm.error} onDismiss={() => confirm.reset()} />}
        </SignInCard>
      }
    />
  );
}
