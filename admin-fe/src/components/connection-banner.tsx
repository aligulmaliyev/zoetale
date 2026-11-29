"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { useIsOnline } from "@/components/error-state";
import { Icon } from "@/components/ui/icon";
import { Spinner } from "@/components/ui/spinner";
import { useMessages } from "@/i18n/locale-provider";
import { getHealth } from "@/lib/api-client";
import { retryDelaySeconds } from "@/lib/describe-error";
import { isNetworkError } from "@/lib/error-message";
import { queryKeys } from "@/lib/query-keys";

/** The banner waits this long before showing, so a blip does not flash it (M41). */
const SHOW_AFTER_MS = 3000;
/** "Back online" stays this long. */
const BACK_ONLINE_MS = 2000;

/**
 * M41: tells the person when the browser is offline or Zoetale cannot be reached. A request
 * that fails on the network marks the connection as lost; after 3 s the banner shows (in
 * the reel colour) and `/health` is polled with the
 * 2, 4, 8 … 30 s backoff. Any successful request turns it into "Back online" for 2 s.
 */
export function ConnectionBanner() {
  const messages = useMessages();
  const queryClient = useQueryClient();
  const isOnline = useIsOnline();
  const [isServerDown, setIsServerDown] = useState(false);
  const [isVisible, setIsVisible] = useState(false);
  const [isBackOnline, setIsBackOnline] = useState(false);
  const attempt = useRef(0);
  const isLost = !isOnline || isServerDown;

  // The moment the connection comes back after the banner was shown: "Back online".
  const [wasLost, setWasLost] = useState(isLost);
  if (wasLost !== isLost) {
    setWasLost(isLost);
    if (isLost) {
      setIsBackOnline(false);
    } else if (isVisible) {
      setIsVisible(false);
      setIsBackOnline(true);
    }
  }

  useEffect(() => {
    function track(action: { type: string; error?: unknown }) {
      if (action.type === "error" && isNetworkError(action.error)) {
        setIsServerDown(true);
      } else if (action.type === "success") {
        setIsServerDown(false);
      }
    }
    const unsubscribeQueries = queryClient.getQueryCache().subscribe((event) => {
      if (event.type === "updated") {
        track(event.action);
      }
    });
    const unsubscribeMutations = queryClient.getMutationCache().subscribe((event) => {
      if (event.type === "updated") {
        track(event.action);
      }
    });
    return () => {
      unsubscribeQueries();
      unsubscribeMutations();
    };
  }, [queryClient]);

  // Show only after the loss has lasted a moment (a blip never flashes the banner).
  useEffect(() => {
    if (!isLost) {
      return;
    }
    const timer = window.setTimeout(() => setIsVisible(true), SHOW_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [isLost]);

  useEffect(() => {
    if (!isBackOnline) {
      return;
    }
    const timer = window.setTimeout(() => setIsBackOnline(false), BACK_ONLINE_MS);
    return () => window.clearTimeout(timer);
  }, [isBackOnline]);

  const health = useQuery({
    queryKey: queryKeys.health,
    queryFn: getHealth,
    enabled: false,
    retry: false,
  });
  const { refetch, errorUpdatedAt } = health;

  // While the server is down (and the browser online), try /health with the backoff; each
  // failure (a new `errorUpdatedAt`) schedules the next, longer wait.
  useEffect(() => {
    if (!isOnline || !isServerDown) {
      return;
    }
    const timer = window.setTimeout(
      () => {
        attempt.current += 1;
        void refetch().then((result) => {
          if (result.isSuccess) {
            attempt.current = 0;
            setIsServerDown(false);
            // Whatever failed while the server was away loads again now, not at its own
            // next retry.
            void queryClient.refetchQueries({
              predicate: (query) => query.state.status === "error",
            });
          }
        });
      },
      retryDelaySeconds(attempt.current) * 1000,
    );
    return () => window.clearTimeout(timer);
  }, [isOnline, isServerDown, refetch, errorUpdatedAt, queryClient]);

  let message: string | null = null;
  if (isVisible && !isOnline) {
    message = messages.connection.offline;
  } else if (isVisible && isServerDown) {
    message = messages.connection.lost;
  }

  return (
    <div role="status" aria-live="polite" className="sticky top-0 z-30">
      {message && (
        <p className="flex items-center justify-center gap-2 border-b border-info bg-info-surface px-4 py-2 text-center text-sm font-medium text-info-strong">
          {isOnline && <Spinner />}
          {message}
        </p>
      )}
      {!message && isBackOnline && (
        <p className="flex items-center justify-center gap-2 border-b border-success bg-success-surface px-4 py-2 text-center text-sm font-medium text-success-strong">
          <Icon name="check" className="size-4" />
          {messages.connection.backOnline}
        </p>
      )}
    </div>
  );
}
