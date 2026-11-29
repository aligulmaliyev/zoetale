"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { Alert } from "@/components/ui/alert";
import { Button, INLINE_LINK_CLASSES } from "@/components/ui/button";
import { Field, INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { requestAccess } from "@/lib/api-client";
import {
  accessErrorsFrom,
  accessProblem,
  accessSource,
  validateAccessRequest,
  type AccessErrors,
  type AccessValues,
} from "@/lib/waitlist";

const EMPTY: AccessValues = { name: "", email: "", wants: "", company: "" };

/**
 * The closed beta's request-access form. `website` is a honeypot: people never see or reach
 * it, so a filled one is a bot (the server stores nothing and answers the same).
 */
export function RequestAccessForm() {
  const messages = useMessages();
  const { locale } = useLocale();
  const text = messages.landing.access;
  const [values, setValues] = useState<AccessValues>(EMPTY);
  const [honeypot, setHoneypot] = useState("");
  const [errors, setErrors] = useState<AccessErrors>({});
  const mutation = useMutation({
    mutationFn: requestAccess,
    onError: (error) => setErrors(accessErrorsFrom(error, messages)),
  });

  if (mutation.isSuccess) {
    return (
      <div
        role="status"
        className="flex items-start gap-3 rounded-card border border-border bg-surface p-6 text-base leading-7"
      >
        <Icon name="checkCircle" className="mt-1 size-5 shrink-0 text-success-strong" />
        <p>{text.done}</p>
      </div>
    );
  }

  function change(field: keyof AccessValues, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    if (errors[field]) {
      setErrors((current) => ({ ...current, [field]: undefined }));
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = validateAccessRequest(values, messages);
    setErrors(found);
    if (Object.values(found).some(Boolean)) {
      return;
    }
    mutation.mutate({
      name: values.name.trim(),
      email: values.email.trim(),
      wants: values.wants.trim(),
      company: values.company.trim(),
      website: honeypot,
      locale,
      ...accessSource(window.location.search, document.referrer, window.location.origin),
    });
  }

  const hasFieldErrors = Object.values(errors).some(Boolean);
  const isSending = mutation.isPending;

  return (
    <form
      noValidate
      onSubmit={submit}
      className="relative flex flex-col gap-5 rounded-card border border-border bg-surface p-5 shadow-low sm:p-6"
    >
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label={text.name} error={errors.name}>
          {(props) => (
            <input
              {...props}
              name="name"
              autoComplete="name"
              maxLength={120}
              value={values.name}
              onChange={(event) => change("name", event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
        <Field label={text.email} error={errors.email}>
          {(props) => (
            <input
              {...props}
              name="email"
              type="email"
              autoComplete="email"
              inputMode="email"
              maxLength={254}
              value={values.email}
              onChange={(event) => change("email", event.target.value)}
              className={INPUT_CLASSES}
            />
          )}
        </Field>
      </div>
      <Field label={text.wants} hint={text.wantsHint} error={errors.wants}>
        {(props) => (
          <textarea
            {...props}
            name="wants"
            rows={4}
            maxLength={1000}
            value={values.wants}
            onChange={(event) => change("wants", event.target.value)}
            className={`${INPUT_CLASSES} h-auto min-h-24 py-2 leading-6`}
          />
        )}
      </Field>
      <Field label={text.company} error={errors.company}>
        {(props) => (
          <input
            {...props}
            name="company"
            autoComplete="organization"
            maxLength={120}
            value={values.company}
            onChange={(event) => change("company", event.target.value)}
            className={INPUT_CLASSES}
          />
        )}
      </Field>
      <div aria-hidden="true" className="absolute -left-[9999px] size-px overflow-hidden">
        <label>
          {text.honeypot}
          <input
            name="website"
            type="text"
            tabIndex={-1}
            autoComplete="off"
            value={honeypot}
            onChange={(event) => setHoneypot(event.target.value)}
          />
        </label>
      </div>
      {mutation.isError && !hasFieldErrors && (
        <Alert tone="error">{accessProblem(mutation.error, messages)}</Alert>
      )}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-xs text-muted">
          {text.privacyNote}{" "}
          <Link href="/privacy" className={INLINE_LINK_CLASSES}>
            {text.privacyLink}
          </Link>
        </p>
        <Button type="submit" variant="primary" size="lg" isLoading={isSending}>
          {isSending ? text.sending : text.submit}
        </Button>
      </div>
    </form>
  );
}
