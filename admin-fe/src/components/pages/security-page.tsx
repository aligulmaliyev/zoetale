"use client";

import { ErrorState } from "@/components/error-state";
import { useState, type FormEvent } from "react";

import { Loading } from "@/components/loading";
import { PageHeader, Section } from "@/components/page-header";
import { codeDigits, PasswordInput } from "@/components/sign-in-page";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClasses, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import {
  useChangePassword,
  useDisableTotp,
  useEnableTotp,
  useSecurity,
  useSetUpTotp,
} from "@/hooks/use-admin";
import { formatDateTime } from "@/i18n/format";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import { ApiError, type AdminSecurityRead, type TotpSetupRead } from "@/lib/api-client";

const MIN_PASSWORD_LENGTH = 12;

/** A Security request's error: the page's own codes as text, anything else as an API error. */
function SecurityError({
  error,
  onDismiss,
  messages,
}: {
  error: unknown;
  onDismiss: () => void;
  messages: Messages;
}) {
  const errors = messages.security.errors;
  if (
    error instanceof ApiError &&
    (error.code === "wrong_password" || error.code === "invalid_code")
  ) {
    return (
      <Alert tone="error" onDismiss={onDismiss}>
        {errors[error.code]}
      </Alert>
    );
  }
  return <ErrorAlert error={error} onDismiss={onDismiss} />;
}

function CodeInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const text = useMessages().security;
  return (
    <Field label={text.code}>
      {(props) => (
        <input
          {...props}
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9]*"
          value={value}
          onChange={(event) => onChange(codeDigits(event.target.value))}
          className={`${INPUT_CLASSES} timecode max-w-40 tracking-[0.3em]`}
        />
      )}
    </Field>
  );
}

function PasswordForm({ security }: { security: AdminSecurityRead }) {
  const messages = useMessages();
  const text = messages.security;
  const { showToast } = useToast();
  const change = useChangePassword();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const tooShort = next !== "" && next.length < MIN_PASSWORD_LENGTH;
  const mismatch = again !== "" && again !== next;
  const canSave =
    next.length >= MIN_PASSWORD_LENGTH &&
    next === again &&
    (!security.has_password || current !== "");

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate(
      { current_password: security.has_password ? current : null, new_password: next },
      {
        onSuccess: () => {
          setCurrent("");
          setNext("");
          setAgain("");
          showToast({ tone: "success", message: text.passwordChanged, duration: 5000 });
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex max-w-md flex-col gap-4 p-4">
      {security.has_password ? (
        <Field label={text.currentPassword}>
          {(props) => (
            <PasswordInput
              {...props}
              value={current}
              onChange={setCurrent}
              autoComplete="current-password"
            />
          )}
        </Field>
      ) : (
        <p className="text-sm text-muted-strong">{text.noPassword}</p>
      )}
      <Field
        label={text.newPassword}
        hint={tooShort ? null : text.passwordRule}
        error={tooShort ? text.passwordTooShort : undefined}
      >
        {(props) => (
          <PasswordInput {...props} value={next} onChange={setNext} autoComplete="new-password" />
        )}
      </Field>
      <Field label={text.confirmPassword} error={mismatch ? text.passwordMismatch : undefined}>
        {(props) => (
          <PasswordInput {...props} value={again} onChange={setAgain} autoComplete="new-password" />
        )}
      </Field>
      {change.error && (
        <SecurityError error={change.error} onDismiss={() => change.reset()} messages={messages} />
      )}
      <Button
        type="submit"
        variant="primary"
        className="self-start"
        isLoading={change.isPending}
        disabled={!canSave}
      >
        {change.isPending
          ? text.saving
          : security.has_password
            ? text.savePassword
            : text.setPassword}
      </Button>
    </form>
  );
}

function TotpSetup({ setup, onNewKey }: { setup: TotpSetupRead; onNewKey: () => void }) {
  const messages = useMessages();
  const text = messages.security;
  const { showToast } = useToast();
  const enable = useEnableTotp();
  const [code, setCode] = useState("");

  async function copy() {
    try {
      await navigator.clipboard.writeText(setup.secret);
      showToast({ tone: "success", message: text.copied, duration: 3000 });
    } catch {
      // Without clipboard access the key stays on screen to copy by hand.
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    enable.mutate(code, {
      onSuccess: () => showToast({ tone: "success", message: text.enabled, duration: 5000 }),
      onError: () => setCode(""),
    });
  }

  return (
    <div className="flex flex-col gap-5 border-t border-divider p-4">
      <div className="flex flex-col gap-3">
        <p className="text-sm font-medium">{text.stepAdd}</p>
        <div>
          <p className="slate mb-1.5 text-muted">{text.key}</p>
          <code
            aria-label={text.key}
            className="timecode inline-flex flex-wrap gap-x-2.5 gap-y-1 rounded-control border border-border bg-surface-inset px-3 py-2 text-base tracking-wide select-all"
          >
            {setup.secret_groups.map((group, index) => (
              <span key={index}>{group}</span>
            ))}
          </code>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" onClick={() => void copy()}>
            {text.copyKey}
          </Button>
          <a href={setup.otpauth_uri} className={INLINE_LINK_CLASSES}>
            {text.openInApp}
          </a>
        </div>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <p className="text-sm font-medium">{text.stepConfirm}</p>
        <CodeInput value={code} onChange={setCode} />
        {enable.error && (
          <SecurityError
            error={enable.error}
            onDismiss={() => enable.reset()}
            messages={messages}
          />
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="submit"
            variant="primary"
            isLoading={enable.isPending}
            disabled={code.length !== 6}
          >
            {enable.isPending ? text.enabling : text.enable}
          </Button>
          <button type="button" onClick={onNewKey} className={buttonClasses("ghost")}>
            {text.newKey}
          </button>
        </div>
      </form>
    </div>
  );
}

function DisableTotpForm() {
  const messages = useMessages();
  const text = messages.security;
  const { showToast } = useToast();
  const disable = useDisableTotp();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    disable.mutate(
      { password, code },
      {
        onSuccess: () => {
          setPassword("");
          setCode("");
          showToast({ tone: "success", message: text.disabled, duration: 4000 });
        },
        onError: () => setCode(""),
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex max-w-md flex-col gap-4 border-t border-divider p-4">
      <div>
        <h3 className="text-sm font-semibold">{text.disableTitle}</h3>
        <p className="mt-1 text-sm text-muted-strong">{text.disableIntro}</p>
      </div>
      <Field label={messages.auth.password}>
        {(props) => (
          <PasswordInput
            {...props}
            value={password}
            onChange={setPassword}
            autoComplete="current-password"
          />
        )}
      </Field>
      <CodeInput value={code} onChange={setCode} />
      {disable.error && (
        <SecurityError
          error={disable.error}
          onDismiss={() => disable.reset()}
          messages={messages}
        />
      )}
      <Button
        type="submit"
        variant="danger"
        className="self-start"
        isLoading={disable.isPending}
        disabled={password === "" || code.length !== 6}
      >
        {disable.isPending ? text.disabling : text.disable}
      </Button>
    </form>
  );
}

function TotpSection({ security }: { security: AdminSecurityRead }) {
  const messages = useMessages();
  const text = messages.security;
  const { locale } = useLocale();
  const setUp = useSetUpTotp();
  const isOn = security.is_totp_enabled;

  return (
    <Section
      id="totp"
      title={text.totpTitle}
      actions={
        <Badge tone={isOn ? "success" : "neutral"}>{isOn ? text.totpOn : text.totpOff}</Badge>
      }
    >
      <div className="flex flex-col gap-3 p-4">
        <p className="max-w-2xl text-sm text-muted-strong">{text.totpIntro}</p>
        {isOn && security.totp_enabled_at && (
          <p className="text-sm">
            <span className="text-muted">{text.totpOnSince}: </span>
            <span className="timecode">{formatDateTime(security.totp_enabled_at, locale)}</span>
          </p>
        )}
        {!isOn && !security.can_set_up_totp && <Alert tone="warning">{text.cannotSetUp}</Alert>}
        {!isOn && security.can_set_up_totp && !setUp.data && (
          <Button
            type="button"
            variant={security.is_totp_required ? "primary" : "secondary"}
            className="self-start"
            isLoading={setUp.isPending}
            onClick={() => setUp.mutate(undefined)}
          >
            {setUp.isPending ? text.settingUp : text.setUp}
          </Button>
        )}
        {setUp.error && (
          <SecurityError error={setUp.error} onDismiss={() => setUp.reset()} messages={messages} />
        )}
      </div>
      {!isOn && setUp.data && (
        <TotpSetup setup={setUp.data} onNewKey={() => setUp.mutate(undefined)} />
      )}
      {isOn && <DisableTotpForm />}
    </Section>
  );
}

export function SecurityPage() {
  const messages = useMessages();
  const text = messages.security;
  const { locale } = useLocale();
  const security = useSecurity();

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={text.title} intro={text.intro} />
      {security.data?.is_totp_required && !security.data.is_totp_enabled && (
        <Alert tone="warning">{text.required}</Alert>
      )}
      {security.error && (
        <ErrorState
          error={security.error}
          onRetry={() => void security.refetch()}
          isRetrying={security.isFetching}
        />
      )}
      {security.isPending && <Loading />}
      {security.data && (
        <>
          <Section
            id="password"
            title={text.passwordTitle}
            actions={
              security.data.password_set_at && (
                <span className="text-xs text-muted">
                  {text.passwordSetOn}:{" "}
                  <span className="timecode">
                    {formatDateTime(security.data.password_set_at, locale)}
                  </span>
                </span>
              )
            }
          >
            <PasswordForm security={security.data} />
          </Section>
          <TotpSection security={security.data} />
        </>
      )}
    </div>
  );
}
