"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { LogoSting } from "@/components/brand";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useAdminMe, useAuthConfig, useCodeLogin, useDevLogin, useLogin } from "@/hooks/use-admin";
import { useMessages } from "@/i18n/locale-provider";
import { ApiError } from "@/lib/api-client";

/** Only same-panel paths are followed after signing in (never another site). */
export function safeNextPath(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/sign-in")
    ? next
    : "/";
}

const KNOWN_ERRORS = [
  "invalid_credentials",
  "invalid_code",
  "challenge_expired",
  "rate_limited",
  "no_access",
] as const;
type SignInErrorCode = (typeof KNOWN_ERRORS)[number];

/** A sign-in error code of the server as text, or null for one it does not know. */
export function signInErrorCode(error: unknown): SignInErrorCode | null {
  if (!(error instanceof ApiError)) return null;
  const code = error.code === "forbidden" ? String(error.details.reason ?? "") : error.code;
  return KNOWN_ERRORS.find((value) => value === code) ?? null;
}

/** The sign-in refusal as text: the server's codes, anything else as a generic failure. */
export function SignInError({ code }: { code: string }) {
  const messages = useMessages();
  const known = KNOWN_ERRORS.find((value): value is SignInErrorCode => value === code);
  return (
    <Alert tone="error">{known ? messages.auth.errors[known] : messages.auth.errors.other}</Alert>
  );
}

/** An error of a sign-in request: a known code as its text, anything else as an API error. */
function RequestError({ error, onDismiss }: { error: unknown; onDismiss: () => void }) {
  const code = signInErrorCode(error);
  return code ? <SignInError code={code} /> : <ErrorAlert error={error} onDismiss={onDismiss} />;
}

/** A typed or pasted code as digits only (spaces and dashes dropped), at most six. */
export function codeDigits(value: string): string {
  return value.replace(/\D/g, "").slice(0, 6);
}

export function PasswordInput({
  value,
  onChange,
  autoComplete,
  ...props
}: {
  id: string;
  "aria-invalid": boolean | undefined;
  "aria-describedby": string | undefined;
  value: string;
  onChange: (value: string) => void;
  autoComplete: string;
}) {
  const messages = useMessages();
  const [isVisible, setIsVisible] = useState(false);
  return (
    <div className="relative">
      <input
        {...props}
        type={isVisible ? "text" : "password"}
        value={value}
        autoComplete={autoComplete}
        required
        onChange={(event) => onChange(event.target.value)}
        className={`${INPUT_CLASSES} pr-11`}
      />
      <button
        type="button"
        onClick={() => setIsVisible((visible) => !visible)}
        aria-pressed={isVisible}
        aria-label={isVisible ? messages.auth.hidePassword : messages.auth.showPassword}
        title={isVisible ? messages.auth.hidePassword : messages.auth.showPassword}
        className={`absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-control text-muted transition-colors hover:text-foreground motion-reduce:transition-none ${FOCUS_RING}`}
      >
        <Icon name={isVisible ? "eyeOff" : "eye"} className="size-4" />
      </button>
    </div>
  );
}

/** Email and password. Signed in: the cached admin makes the page go on; with TOTP on, the
 * code step follows. */
function PasswordStep({ onChallenge }: { onChallenge: (challenge: string) => void }) {
  const text = useMessages().auth;
  const login = useLogin();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate(
      { email: email.trim(), password },
      {
        onSuccess: (outcome) => {
          setPassword("");
          if (outcome.totp_required && outcome.challenge) onChallenge(outcome.challenge);
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <Field label={text.email}>
        {(props) => (
          <input
            {...props}
            type="email"
            value={email}
            autoComplete="username"
            required
            autoFocus
            onChange={(event) => setEmail(event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <Field label={text.password}>
        {(props) => (
          <PasswordInput
            {...props}
            value={password}
            onChange={setPassword}
            autoComplete="current-password"
          />
        )}
      </Field>
      {login.error && <RequestError error={login.error} onDismiss={() => login.reset()} />}
      <Button
        type="submit"
        variant="primary"
        size="lg"
        isLoading={login.isPending}
        disabled={email.trim() === "" || password === ""}
      >
        {login.isPending ? text.signingIn : text.submit}
      </Button>
    </form>
  );
}

function CodeStep({ challenge, onRestart }: { challenge: string; onRestart: () => void }) {
  const text = useMessages().auth;
  const codeLogin = useCodeLogin();
  const [code, setCode] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const isExpired = signInErrorCode(codeLogin.error) === "challenge_expired";

  useEffect(() => inputRef.current?.focus(), []);

  function submit(event: FormEvent) {
    event.preventDefault();
    codeLogin.mutate(
      { challenge, code },
      {
        onError: () => {
          setCode("");
          inputRef.current?.focus();
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h2 className="text-base font-semibold">{text.codeTitle}</h2>
        <p className="text-sm leading-6 text-muted-strong">{text.codeIntro}</p>
      </div>
      <Field label={text.code}>
        {(props) => (
          <input
            {...props}
            ref={inputRef}
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            value={code}
            onChange={(event) => setCode(codeDigits(event.target.value))}
            className={`${INPUT_CLASSES} timecode text-center text-lg tracking-[0.4em]`}
          />
        )}
      </Field>
      {codeLogin.error && (
        <RequestError error={codeLogin.error} onDismiss={() => codeLogin.reset()} />
      )}
      {isExpired ? (
        <Button type="button" variant="primary" size="lg" onClick={onRestart}>
          {text.useAnotherAccount}
        </Button>
      ) : (
        <Button
          type="submit"
          variant="primary"
          size="lg"
          isLoading={codeLogin.isPending}
          disabled={code.length !== 6}
        >
          {codeLogin.isPending ? text.verifying : text.codeSubmit}
        </Button>
      )}
      <button
        type="button"
        onClick={onRestart}
        className={`self-start rounded-control text-sm font-medium text-muted-strong underline underline-offset-4 hover:text-foreground ${FOCUS_RING}`}
      >
        {text.useAnotherAccount}
      </button>
    </form>
  );
}

function DevSignIn() {
  const text = useMessages().auth;
  const devLogin = useDevLogin();
  const [email, setEmail] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    devLogin.mutate(email.trim());
  }

  return (
    <section aria-labelledby="dev-sign-in-heading" className="border-t border-divider pt-6">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 id="dev-sign-in-heading" className="text-base font-semibold">
            {text.devTitle}
          </h2>
          <p className="mt-1 text-sm leading-6 text-muted-strong">{text.devHint}</p>
        </div>
        <Badge tone="neutral">{text.devOnlyLabel}</Badge>
      </div>
      <form onSubmit={submit} className="mt-4 flex flex-col gap-3">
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
        <Button type="submit" isLoading={devLogin.isPending} disabled={email.trim() === ""}>
          {devLogin.isPending ? text.signingIn : text.devSubmit}
        </Button>
        {devLogin.error && (
          <RequestError error={devLogin.error} onDismiss={() => devLogin.reset()} />
        )}
      </form>
    </section>
  );
}

export function SignInPage() {
  const messages = useMessages();
  const text = messages.auth;
  const params = useSearchParams();
  const router = useRouter();
  const config = useAuthConfig();
  const me = useAdminMe();
  const [challenge, setChallenge] = useState<string | null>(null);
  const next = safeNextPath(params.get("next"));
  const error = params.get("error");

  // Signed in (here, or by any step below, which caches the admin): go on; an admin who must
  // turn on an authenticator code goes to the Security page.
  useEffect(() => {
    if (me.data) router.replace(me.data.must_set_up_totp ? "/security" : next);
  }, [me.data, next, router]);

  return (
    <div className="flex min-h-full flex-1 flex-col bg-background">
      <header className="flex items-center justify-between gap-3 border-b border-divider px-4 py-3 sm:px-6">
        <span className="flex items-center gap-2">
          <LogoSting size="md" name={messages.app.name} />
          <Badge tone="neutral">{messages.app.adminLabel}</Badge>
        </span>
        <span className="flex items-center gap-2">
          <LanguageSwitcher />
          <ThemeSwitcher />
        </span>
      </header>
      <main
        id="main"
        tabIndex={-1}
        className="flex flex-1 items-start justify-center px-4 py-10 focus:outline-none sm:items-center sm:py-16"
      >
        <Card className="flex w-full max-w-md flex-col gap-6 p-6 sm:p-8">
          <div className="flex flex-col gap-2">
            <h1 className="font-display text-2xl leading-tight font-semibold tracking-[-0.02em]">
              {text.title}
            </h1>
            <p className="text-sm leading-6 text-muted-strong">{text.intro}</p>
          </div>
          {error && <SignInError code={error} />}
          {challenge ? (
            <CodeStep challenge={challenge} onRestart={() => setChallenge(null)} />
          ) : (
            <>
              <PasswordStep onChallenge={setChallenge} />
              <p className="text-xs leading-5 text-muted">{text.noPasswordHint}</p>
            </>
          )}
          {config.error && (
            <ErrorAlert error={config.error} onRetry={() => void config.refetch()} />
          )}
          {config.data?.is_dev_login_enabled && !challenge && <DevSignIn />}
        </Card>
      </main>
    </div>
  );
}
