"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { Credits } from "@/components/credits";
import { StorageBar } from "@/components/storage-bar";
import { ErrorAlert } from "@/components/ui/alert";
import { Button, buttonClasses } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import {
  useDeleteAccount,
  useEmailPreferences,
  useUpdateEmailPreferences,
} from "@/hooks/use-account";
import { useBillingMe } from "@/hooks/use-billing";
import { useMe } from "@/hooks/use-auth";
import { useDeleteVoiceSamples, useVoiceSamples } from "@/hooks/use-deletion";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { EmailPreferencesUpdate } from "@/lib/api-client";
import { formatBytes } from "@/lib/export";
import { routes } from "@/lib/routes";

/** The Account page: the plan and credits (details on Plan & billing), storage, the email
 * switches (M50), and deleting the account. M42: no key and no Gemini terms; the platform
 * pays. */
export function AccountPage() {
  const text = useMessages().account;
  const me = useMe();

  return (
    <main id="main" className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-8">
      <h1 className="font-display text-2xl font-semibold tracking-[-0.02em]">{text.title}</h1>
      <PlanSection />
      <StorageSection />
      <EmailsSection />
      {me.data?.email && <DeleteAccountSection email={me.data.email} />}
    </main>
  );
}

/** The plan and the credits available now, with the way to Plan & billing. */
function PlanSection() {
  const messages = useMessages();
  const text = messages.credits;
  const { locale } = useLocale();
  const billing = useBillingMe();
  const data = billing.data;
  return (
    <section className="flex flex-col gap-4 border-y border-border py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{text.planAndBilling}</h2>
        <Link href={routes.billing} className={buttonClasses("secondary")}>
          {messages.billing.manage}
        </Link>
      </div>
      {billing.error && <ErrorAlert error={billing.error} />}
      {!data && !billing.error && <Spinner />}
      {data && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
          <dt className="text-muted">{messages.billing.currentPlan}</dt>
          <dd className="font-medium">{data.plan_name[locale] ?? data.plan_name.en}</dd>
          <dt className="text-muted">{text.available}</dt>
          <dd>
            {data.credits.is_unlimited ? (
              text.unlimited
            ) : (
              <Credits value={data.credits.available} />
            )}
          </dd>
        </dl>
      )}
    </section>
  );
}

/** Space: a link to Free up space, and the stored voice samples (deleted on their own). */
function StorageSection() {
  const messages = useMessages();
  const text = messages.account.voiceSamples;
  const samples = useVoiceSamples();
  const remove = useDeleteVoiceSamples();
  const [isConfirming, setIsConfirming] = useState(false);
  const { showToast } = useToast();
  const bytes = samples.data?.bytes ?? 0;

  return (
    <section className="flex flex-col gap-4 border-y border-border py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{messages.storage.title}</h2>
        <Link href={routes.storage} className={buttonClasses("secondary")}>
          {messages.cleanup.link}
        </Link>
      </div>
      <StorageBar />
      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold">{text.title}</h3>
        <p className="text-sm text-muted-strong">{text.intro}</p>
        {samples.error && <ErrorAlert error={samples.error} />}
        {samples.data &&
          (bytes > 0 ? (
            <div>
              <Button onClick={() => setIsConfirming(true)}>
                {text.delete(formatBytes(bytes))}
              </Button>
            </div>
          ) : (
            <p className="text-sm text-muted">{text.none}</p>
          ))}
        {remove.error && <ErrorAlert error={remove.error} onDismiss={() => remove.reset()} />}
      </div>
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.confirmTitle}
        confirmLabel={messages.common.delete}
        isConfirming={remove.isPending}
        onConfirm={() =>
          remove.mutate(undefined, {
            onSuccess: () => showToast({ tone: "success", message: text.deleted }),
            onSettled: () => setIsConfirming(false),
          })
        }
        onCancel={() => setIsConfirming(false)}
      >
        {text.confirmBody}
      </ConfirmDialog>
    </section>
  );
}

/** M50: Studio and Credits emails on or off (account emails always go). The section the
 * emails' "Email settings" link opens (`#emails`). */
function EmailsSection() {
  const text = useMessages().account.emails;
  const preferences = useEmailPreferences();
  const update = useUpdateEmailPreferences();
  const { showToast } = useToast();
  const data = preferences.data;

  function change(body: EmailPreferencesUpdate) {
    update.mutate(body, {
      onSuccess: () => showToast({ tone: "success", message: text.saved }),
    });
  }

  return (
    <section
      id="emails"
      aria-labelledby="emails-title"
      className="flex scroll-mt-6 flex-col gap-4 border-y border-border py-6"
    >
      <h2 id="emails-title" className="text-lg font-semibold">
        {text.title}
      </h2>
      <p className="text-sm text-muted-strong">{text.intro}</p>
      {preferences.error && <ErrorAlert error={preferences.error} />}
      {!data && !preferences.error && <Spinner />}
      {data && (
        <div className="flex flex-col gap-3">
          <EmailSwitch
            label={text.studio}
            hint={text.studioHint}
            isOn={data.is_studio_email_enabled}
            isDisabled={update.isPending}
            onChange={(isOn) => change({ is_studio_email_enabled: isOn })}
          />
          <EmailSwitch
            label={text.credits}
            hint={text.creditsHint}
            isOn={data.is_credits_email_enabled}
            isDisabled={update.isPending}
            onChange={(isOn) => change({ is_credits_email_enabled: isOn })}
          />
        </div>
      )}
      {update.error && <ErrorAlert error={update.error} onDismiss={() => update.reset()} />}
    </section>
  );
}

function EmailSwitch({
  label,
  hint,
  isOn,
  isDisabled,
  onChange,
}: {
  label: string;
  hint: string;
  isOn: boolean;
  isDisabled: boolean;
  onChange: (isOn: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-2 text-sm">
      <input
        id={id}
        type="checkbox"
        role="switch"
        className="mt-0.5"
        checked={isOn}
        disabled={isDisabled}
        aria-describedby={`${id}-hint`}
        onChange={(event) => onChange(event.target.checked)}
      />
      <div className="flex flex-col gap-0.5">
        <label htmlFor={id} className="font-medium">
          {label}
        </label>
        <p id={`${id}-hint`} className="text-xs text-muted">
          {hint}
        </p>
      </div>
    </div>
  );
}

function DeleteAccountSection({ email }: { email: string }) {
  const text = useMessages().account;
  const router = useRouter();
  const deletion = useDeleteAccount();
  const [typed, setTyped] = useState("");
  const [isConfirming, setIsConfirming] = useState(false);
  const isMatching = typed.trim().toLowerCase() === email.toLowerCase();

  return (
    <section className="flex flex-col gap-4 border-y border-danger py-6">
      <h2 className="text-lg font-semibold text-danger-strong">{text.deletion.title}</h2>
      <p className="text-sm text-muted-strong">{text.deletion.intro}</p>
      <Field label={text.deletion.label}>
        {(control) => (
          <input
            {...control}
            type="email"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            autoComplete="off"
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <div>
        <Button variant="danger" disabled={!isMatching} onClick={() => setIsConfirming(true)}>
          {text.deletion.submit}
        </Button>
      </div>
      {deletion.error && <ErrorAlert error={deletion.error} onDismiss={() => deletion.reset()} />}
      <ConfirmDialog
        isOpen={isConfirming}
        title={text.deletion.confirmTitle}
        confirmLabel={text.deletion.confirm}
        isConfirming={deletion.isPending}
        onConfirm={() =>
          deletion.mutate(typed.trim(), {
            onSuccess: () => router.replace("/sign-in"),
            onError: () => setIsConfirming(false),
          })
        }
        onCancel={() => setIsConfirming(false)}
      >
        {text.deletion.confirmBody}
      </ConfirmDialog>
    </section>
  );
}
