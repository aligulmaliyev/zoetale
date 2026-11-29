"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";

import { useMessages } from "@/i18n/locale-provider";
import type { JobRead } from "@/lib/api-client";
import { jobTypesToAnnounce } from "@/lib/notifications";

type Permission = NotificationPermission | "unsupported";

function currentPermission(): Permission {
  return typeof Notification === "undefined" ? "unsupported" : Notification.permission;
}

const permissionListeners = new Set<() => void>();

function subscribeToPermission(listener: () => void): () => void {
  permissionListeners.add(listener);
  return () => permissionListeners.delete(listener);
}

/** Whether the browser may show notifications, and how to ask for it. */
export function useNotificationPermission() {
  const permission = useSyncExternalStore(
    subscribeToPermission,
    currentPermission,
    () => "unsupported" as const,
  );
  const request = useCallback(async () => {
    if (typeof Notification === "undefined") {
      return;
    }
    await Notification.requestPermission();
    permissionListeners.forEach((listener) => listener());
  }, []);
  return { permission, request };
}

/**
 * Announces finished long jobs (clips, renders, exports, music) with a browser notification,
 * only while the tab is hidden and only if the user allowed notifications.
 */
export function useAnnounceFinishedJobs() {
  const messages = useMessages();
  return useCallback(
    (finished: JobRead[]) => {
      if (currentPermission() !== "granted" || document.visibilityState !== "hidden") {
        return;
      }
      for (const jobType of jobTypesToAnnounce(finished)) {
        new Notification(messages.app.name, {
          body: messages.notifications.done[jobType],
          tag: `ai-video-studio-${jobType}`,
        });
      }
    },
    [messages],
  );
}

/** Keeps "(3) " in front of the tab title while items wait for review. */
export function useTitleBadge(title: string | null, reviewCount: number) {
  useEffect(() => {
    if (title === null) {
      return;
    }
    const previous = document.title;
    document.title = `${reviewCount > 0 ? `(${reviewCount}) ` : ""}${title}`;
    return () => {
      document.title = previous;
    };
  }, [title, reviewCount]);
}
