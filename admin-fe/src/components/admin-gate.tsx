"use client";

import { useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { AdminShell } from "@/components/admin-shell";
import { LogoLoader } from "@/components/brand";
import { ErrorState } from "@/components/error-state";
import { useAdminMe } from "@/hooks/use-admin";
import { useMessages } from "@/i18n/locale-provider";
import { ApiError, setSessionProblemHandler } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

export const SIGN_IN_PATH = "/sign-in";
/** M40: the one page an admin may use before turning on an authenticator code when the
 * server requires one (ADMIN_REQUIRE_TOTP). */
export const SECURITY_PATH = "/security";

/** Where a signed-out visitor goes, coming back to `pathname` afterwards. */
export function signInRedirect(pathname: string): string {
  return pathname === "/" ? SIGN_IN_PATH : `${SIGN_IN_PATH}?next=${encodeURIComponent(pathname)}`;
}

/**
 * Every page but sign-in needs a live admin session on this origin. Without one the browser
 * goes to sign in; an admin route answering 401 or 404 later makes the gate check the session
 * again (a 404 for a row that is gone leaves it signed in). M40: an admin who must turn on an
 * authenticator code first sees only the Security page.
 */
export function AdminGate({ children }: { children: ReactNode }) {
  const messages = useMessages();
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const isSignIn = pathname === SIGN_IN_PATH;
  const me = useAdminMe();
  const isSignedOut = me.error instanceof ApiError && me.error.status === 401;

  useEffect(
    () =>
      setSessionProblemHandler(() => {
        void queryClient.invalidateQueries({ queryKey: queryKeys.me });
      }),
    [queryClient],
  );

  const mustSetUpTotp = me.data?.must_set_up_totp === true;
  useEffect(() => {
    if (!isSignIn && mustSetUpTotp && pathname !== SECURITY_PATH) {
      router.replace(SECURITY_PATH);
    }
  }, [isSignIn, mustSetUpTotp, pathname, router]);

  useEffect(() => {
    if (!isSignIn && isSignedOut) {
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== queryKeys.me[0],
      });
      router.replace(signInRedirect(window.location.pathname));
    }
  }, [isSignIn, isSignedOut, queryClient, router]);

  if (isSignIn) {
    return <>{children}</>;
  }
  if (me.data && mustSetUpTotp && pathname !== SECURITY_PATH) {
    return <LogoLoader label={messages.auth.checking} />;
  }
  if (me.data) {
    return <AdminShell me={me.data}>{children}</AdminShell>;
  }
  if (me.error && !isSignedOut) {
    return (
      <main className="flex min-h-dvh flex-col">
        <ErrorState error={me.error} onRetry={() => void me.refetch()} isRetrying={me.isFetching} />
      </main>
    );
  }
  return <LogoLoader label={messages.auth.checking} />;
}
