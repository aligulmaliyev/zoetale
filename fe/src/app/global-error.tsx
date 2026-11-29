"use client";

import { useEffect, useSyncExternalStore } from "react";

import { BrandMark } from "@/components/brand";
import { LOCALE_COOKIE, toLocale } from "@/i18n/locales";
import { getMessages } from "@/i18n/messages";
import { THEME_COOKIE, toTheme } from "@/lib/theme";

import "./globals.css";

function readCookie(name: string): string | null {
  const entry = document.cookie.split("; ").find((part) => part.startsWith(`${name}=`));
  return entry ? decodeURIComponent(entry.slice(name.length + 1)) : null;
}

function noSubscription() {
  return () => {};
}

/**
 * M41: the root layout itself failed, so there are no providers: this page renders its own
 * document and reads the language and theme from their cookies.
 */
export default function GlobalError({
  error,
  retry,
}: {
  error: Error & { digest?: string };
  retry: () => void;
}) {
  const locale = useSyncExternalStore(
    noSubscription,
    () => toLocale(readCookie(LOCALE_COOKIE)),
    () => toLocale(null),
  );
  const theme = useSyncExternalStore(
    noSubscription,
    () => toTheme(readCookie(THEME_COOKIE)),
    () => toTheme(null),
  );
  const messages = getMessages(locale);
  const text = messages.errorStates;
  const { title, body } = text.kinds.server;

  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <html lang={locale} data-theme={theme}>
      <body className="flex min-h-screen items-center justify-center bg-background px-4 text-foreground antialiased">
        <title>{title}</title>
        <main
          role="alert"
          className="flex w-full max-w-md flex-col items-center gap-4 rounded-card border border-border bg-panel px-6 py-8 text-center shadow-low"
        >
          <BrandMark tone="mono" className="size-8 opacity-40" />
          <h1 className="text-lg font-semibold">{title}</h1>
          <p className="text-sm leading-6 text-muted-strong">{body}</p>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              onClick={retry}
              className="inline-flex min-h-control items-center rounded-control bg-primary px-3 text-sm font-medium text-primary-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            >
              {text.tryAgain}
            </button>
            {/* A full reload: the client router may be what failed. */}
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a
              href="/"
              className="inline-flex min-h-control items-center rounded-control border border-border px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            >
              {text.goHome}
            </a>
          </div>
          {error.digest && (
            <p className="text-xs text-muted">
              {text.errorId}: <code className="timecode">{error.digest}</code>
            </p>
          )}
        </main>
      </body>
    </html>
  );
}
