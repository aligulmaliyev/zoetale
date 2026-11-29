"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { AppShell } from "@/components/app-shell";
import { LogoLoader } from "@/components/brand";
import { ErrorState } from "@/components/error-state";
import { useMe } from "@/hooks/use-auth";
import { useMessages } from "@/i18n/locale-provider";
import { ApiError, setAuthProblemHandler } from "@/lib/api-client";
import { isStudioPath } from "@/lib/routes";

/** The page's path with its query (the browser's, when there is one), so sign-in brings the
 * user back to exactly where they were. */
function currentPathWithQuery(pathname: string): string {
  return typeof window === "undefined" ? pathname : `${pathname}${window.location.search}`;
}

/** Where a signed-out or unconfirmed user goes, coming back to `pathname` afterwards. */
export function redirectFor(problem: "signed_out" | "age_not_confirmed", pathname: string): string {
  const next = encodeURIComponent(pathname);
  return problem === "signed_out" ? `/sign-in?next=${next}` : `/confirm-age?next=${next}`;
}

/**
 * M46: the studio's guard, mounted only by its layout (`/app/*`): a signed-in user who
 * confirmed being 18 or older sees the studio; anyone else goes to sign in (or to confirm),
 * and back afterwards. A 401 or the missing confirmation on any later request does the same.
 * The public pages (the landing, pricing, legal pages, sign-in) are never guarded.
 */
export function AuthGate({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const pathname = usePathname();
  const router = useRouter();
  const me = useMe();
  const isSignedOut = me.error instanceof ApiError && me.error.status === 401;
  const isUnconfirmed = me.data !== undefined && !me.data.is_age_confirmed;

  useEffect(
    () =>
      setAuthProblemHandler((problem) => {
        const currentPath = window.location.pathname;
        if (isStudioPath(currentPath)) {
          router.replace(redirectFor(problem, `${currentPath}${window.location.search}`));
        }
      }),
    [router],
  );
  useEffect(() => {
    // The sign-in page may open over the studio (the `@modal` route intercepts it), which
    // keeps this guard mounted on `/sign-in`: redirect only from a studio page, or the
    // `next` would point at the sign-in page itself.
    if (!isStudioPath(pathname)) {
      return;
    }
    if (isSignedOut) {
      router.replace(redirectFor("signed_out", currentPathWithQuery(pathname)));
    } else if (isUnconfirmed) {
      router.replace(redirectFor("age_not_confirmed", currentPathWithQuery(pathname)));
    }
  }, [isSignedOut, isUnconfirmed, pathname, router]);

  if (!me.data && me.error && !isSignedOut) {
    // M41: the session cannot be checked (the server is down or failing): say so, and keep
    // retrying, instead of waiting behind the loader.
    return (
      <main className="flex min-h-dvh flex-col">
        <ErrorState error={me.error} onRetry={() => void me.refetch()} isRetrying={me.isFetching} />
      </main>
    );
  }
  if (!me.data || isUnconfirmed) {
    return <LogoLoader label={messages.auth.loading} />;
  }
  return <AppShell me={me.data}>{children}</AppShell>;
}
