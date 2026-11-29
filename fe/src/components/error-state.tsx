"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { Button, INLINE_LINK_CLASSES, buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Zoe } from "@/components/zoe";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import {
  describeError,
  retryDelaySeconds,
  type DescribedError,
  type ErrorAction,
} from "@/lib/describe-error";
import { isStudioPath, routes } from "@/lib/routes";

function subscribeToOnline(onChange: () => void) {
  window.addEventListener("online", onChange);
  window.addEventListener("offline", onChange);
  return () => {
    window.removeEventListener("online", onChange);
    window.removeEventListener("offline", onChange);
  };
}

/** `navigator.onLine`, kept up to date (true on the server). */
export function useIsOnline(): boolean {
  return useSyncExternalStore(
    subscribeToOnline,
    () => navigator.onLine,
    () => true,
  );
}

/** M41: `describeError` with the page's language, connection, and environment. */
export function useDescribedError(error: unknown): DescribedError {
  const messages = useMessages();
  const { locale } = useLocale();
  const isOnline = useIsOnline();
  return describeError(error, messages, {
    locale,
    isOnline,
    isDevelopment: process.env.NODE_ENV === "development",
  });
}

/**
 * Counts down to the next automatic retry (2, 4, 8, … 30 s, or the server's `Retry-After`)
 * and calls `onRetry` when it reaches zero; null when this kind does not retry by itself.
 */
function useAutoRetry(described: DescribedError, onRetry: (() => void) | undefined) {
  const attempt = useRef(0);
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  const shouldRetry = described.retriesByItself && onRetry !== undefined;
  const { retryAfterSeconds } = described;

  useEffect(() => {
    if (!shouldRetry) {
      return;
    }
    const deadline = Date.now() + 1000 * (retryAfterSeconds ?? retryDelaySeconds(attempt.current));
    function tick() {
      const left = Math.ceil((deadline - Date.now()) / 1000);
      if (left <= 0) {
        window.clearInterval(timer);
        attempt.current += 1;
        setSecondsLeft(null);
        onRetry?.();
      } else {
        setSecondsLeft(left);
      }
    }
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, 1000);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
    // A new failure (a new described error) starts the next, longer wait.
  }, [shouldRetry, retryAfterSeconds, onRetry, described]);

  return shouldRetry ? secondsLeft : null;
}

function ErrorId({ requestId }: { requestId: string }) {
  const text = useMessages().errorStates;
  const [isCopied, setIsCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(requestId);
      setIsCopied(true);
      window.setTimeout(() => setIsCopied(false), 2000);
    } catch {
      setIsCopied(false);
    }
  }

  return (
    <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <span>{text.errorId}:</span>
      <code className="timecode rounded-control bg-surface px-1.5 py-0.5 text-foreground">
        {requestId}
      </code>
      <button
        type="button"
        onClick={() => void copy()}
        aria-label={text.copyId}
        title={text.copyId}
        className="inline-flex items-center gap-1 rounded-control px-1 py-0.5 text-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <Icon name={isCopied ? "check" : "copy"} className="size-3.5" />
        <span aria-live="polite">{isCopied ? text.copied : null}</span>
      </button>
    </p>
  );
}

function MoreDetails({ described }: { described: DescribedError }) {
  const text = useMessages().errorStates;
  return (
    <>
      {described.serverText && (
        <details className="text-xs text-muted">
          <summary className="cursor-pointer select-none hover:text-foreground">
            {text.serverText}
          </summary>
          <p lang="en" className="mt-1 break-words">
            {described.serverText}
          </p>
        </details>
      )}
      {described.debug && (
        <details className="text-xs text-muted">
          <summary className="cursor-pointer select-none hover:text-foreground">
            {text.devDetails}
          </summary>
          <dl className="timecode mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 break-all">
            <dt>{text.endpoint}</dt>
            <dd>{described.debug.endpoint ?? "—"}</dd>
            <dt>{text.status}</dt>
            <dd>{described.debug.status ?? "—"}</dd>
            <dt>{text.code}</dt>
            <dd>{described.debug.code ?? "—"}</dd>
          </dl>
        </details>
      )}
    </>
  );
}

const SECONDARY_HREFS: Partial<Record<ErrorAction, string>> = {
  signIn: "/sign-in",
  billing: routes.billing,
  storage: routes.storage,
};

function actionLabel(action: ErrorAction, text: ReturnType<typeof useMessages>["errorStates"]) {
  switch (action) {
    case "home":
      return text.goHome;
    case "signIn":
      return text.signIn;
    case "billing":
      return text.openBilling;
    case "storage":
      return text.freeUpSpace;
    default:
      return text.tryAgain;
  }
}

interface ErrorStateProps {
  error: unknown;
  /** Try again (a refetch, or Next.js's `reset`); without it there is no "Try again". */
  onRetry?: () => void;
  /** True while the retry runs (the button shows a spinner). */
  isRetrying?: boolean;
  /** `page`: a centred card in the page area; `section`: inside one panel's card. */
  variant?: "page" | "section";
  /** Overrides the described error (e.g. Next.js's not-found page has no error object). */
  described?: DescribedError;
}

/**
 * M41: one failure, explained: what happened, what still works, and what to do. The page
 * variant replaces the page's content (the app shell stays usable); the section variant
 * stays inside its panel so the rest of the page keeps working.
 */
export function ErrorState({
  error,
  onRetry,
  isRetrying = false,
  variant = "page",
  described: given,
}: ErrorStateProps) {
  const text = useMessages().errorStates;
  const fromError = useDescribedError(error);
  const described = given ?? fromError;
  const secondsLeft = useAutoRetry(described, onRetry);
  const canRetry = onRetry !== undefined && described.actions.includes("retry");
  const links = described.actions.filter((action) => action !== "retry");
  // M46: "Home" is the studio's home inside the studio, the landing anywhere else.
  const home = isStudioPath(usePathname() ?? "") ? routes.home : "/";

  if (variant === "section") {
    return (
      <div role="alert" className="flex items-start gap-3 py-2 text-sm">
        <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-muted" />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="font-medium">{described.title}</p>
          <p className="text-muted-strong">{described.body}</p>
          {secondsLeft !== null && (
            <p className="text-xs text-muted" aria-live="polite">
              {text.retryingIn(secondsLeft)}
            </p>
          )}
          {described.requestId && <ErrorId requestId={described.requestId} />}
          <MoreDetails described={described} />
          {canRetry && (
            <button
              type="button"
              onClick={onRetry}
              disabled={isRetrying}
              className={`self-start ${INLINE_LINK_CLASSES}`}
            >
              {isRetrying ? text.trying : text.retry}
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-1 items-start justify-center px-4 py-12 sm:items-center">
      <section
        role="alert"
        className="flex w-full max-w-md flex-col items-center gap-4 rounded-card border border-border bg-panel px-6 py-8 text-center shadow-low"
      >
        <Zoe pose="oops" size={128} className="max-sm:size-24!" />
        <div className="flex flex-col gap-2">
          <h1 className="font-display text-lg font-semibold tracking-[-0.02em]">
            {described.title}
          </h1>
          <p className="text-sm leading-6 text-muted-strong">{described.body}</p>
          {secondsLeft !== null && (
            <p className="text-xs text-muted" aria-live="polite">
              {text.retryingIn(secondsLeft)}
            </p>
          )}
        </div>
        {(canRetry || links.length > 0) && (
          <div className="flex flex-wrap items-center justify-center gap-2">
            {canRetry && (
              <Button variant="primary" onClick={onRetry} isLoading={isRetrying}>
                {isRetrying ? text.trying : text.tryAgain}
              </Button>
            )}
            {links.map((action) => (
              <Link
                key={action}
                href={action === "home" ? home : (SECONDARY_HREFS[action] ?? home)}
                className={buttonClasses(canRetry ? "secondary" : "primary")}
              >
                {actionLabel(action, text)}
              </Link>
            ))}
          </div>
        )}
        {described.requestId && <ErrorId requestId={described.requestId} />}
        <div className="flex w-full flex-col items-start gap-1 text-left">
          <MoreDetails described={described} />
        </div>
      </section>
    </div>
  );
}
