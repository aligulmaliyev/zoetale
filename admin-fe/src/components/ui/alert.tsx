"use client";

import type { ReactNode } from "react";

import { Icon, type IconName } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { toReadableError } from "@/lib/error-message";

type AlertTone = "error" | "warning" | "info" | "success";

const TONE_CLASSES: Record<AlertTone, string> = {
  error: "border-danger/35 bg-danger-surface text-danger-strong",
  warning: "border-accent/35 bg-accent-surface text-accent-foreground",
  info: "border-info/35 bg-info-surface text-info-strong",
  success: "border-success/35 bg-success-surface text-success-strong",
};

const TONE_ICONS: Record<AlertTone, IconName> = {
  error: "alert",
  warning: "alert",
  info: "info",
  success: "checkCircle",
};

interface AlertProps {
  tone: AlertTone;
  title?: string | null;
  children: ReactNode;
  onDismiss?: () => void;
}

export function Alert({ tone, title, children, onDismiss }: AlertProps) {
  const messages = useMessages();
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`flex items-start gap-3 rounded-control border px-4 py-3 text-sm ${TONE_CLASSES[tone]}`}
    >
      <Icon name={TONE_ICONS[tone]} className="mt-0.5 size-4" />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        <div className="break-words">{children}</div>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label={messages.common.dismiss}
          className="-m-1 rounded-control p-1 opacity-70 hover:opacity-100 focus-visible:outline-2 focus-visible:outline-current"
        >
          <Icon name="close" className="size-4" />
        </button>
      )}
    </div>
  );
}

/** Shows an API or network error as readable text, with "Try again" when it can be retried. */
export function ErrorAlert({
  error,
  onDismiss,
  onRetry,
}: {
  error: unknown;
  onDismiss?: () => void;
  onRetry?: () => void;
}) {
  const messages = useMessages();
  const { title, message } = toReadableError(error, messages);
  return (
    <Alert tone="error" title={title} onDismiss={onDismiss}>
      {message}
      {onRetry && (
        <>
          {" "}
          <button
            type="button"
            onClick={onRetry}
            className="font-medium underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current"
          >
            {messages.common.retry}
          </button>
        </>
      )}
    </Alert>
  );
}
