"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  getNotifications,
  markAllNotificationsRead,
  markNotificationPopupShown,
  markNotificationRead,
  markNotificationsSeen,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** M51: polled every minute (and on focus, TanStack Query's default). */
export const NOTIFICATIONS_POLL_MS = 60_000;

/** M51: the bell's notifications, the unread count, and the next pop-up. */
export function useNotifications() {
  return useQuery({
    queryKey: queryKeys.notifications,
    queryFn: getNotifications,
    refetchInterval: NOTIFICATIONS_POLL_MS,
    staleTime: NOTIFICATIONS_POLL_MS / 2,
  });
}

function useNotificationChange<Variables>(mutationFn: (variables: Variables) => Promise<void>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.notifications }),
  });
}

export function useMarkNotificationsSeen() {
  return useNotificationChange(markNotificationsSeen);
}

export function useMarkAllNotificationsRead() {
  return useNotificationChange(markAllNotificationsRead);
}

export function useMarkNotificationRead() {
  return useNotificationChange(markNotificationRead);
}

export function useMarkNotificationPopupShown() {
  return useNotificationChange(markNotificationPopupShown);
}
