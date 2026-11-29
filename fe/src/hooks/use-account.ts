"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteAccount,
  getEmailPreferences,
  getStorage,
  readUnsubscribeLink,
  unsubscribeWithLink,
  updateEmailPreferences,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** Everything cached belonged to the deleted account and is dropped. */
export function useDeleteAccount() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteAccount,
    onSuccess: () => queryClient.clear(),
  });
}

/** The storage used against the quota; counted again soon while the count is stale. */
export function useStorage() {
  return useQuery({
    queryKey: queryKeys.storage,
    queryFn: getStorage,
    refetchInterval: (query) => (query.state.data?.is_stale ? 30_000 : false),
  });
}

/** M50: the Studio and Credits email switches. */
export function useEmailPreferences() {
  return useQuery({ queryKey: queryKeys.emailPreferences, queryFn: getEmailPreferences });
}

export function useUpdateEmailPreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: updateEmailPreferences,
    onSuccess: (preferences) => queryClient.setQueryData(queryKeys.emailPreferences, preferences),
  });
}

/** M50 (public): what an unsubscribe link would turn off (read once; a 422 is final). */
export function useUnsubscribeLink(token: string | null) {
  return useQuery({
    queryKey: queryKeys.unsubscribeLink(token ?? ""),
    queryFn: () => readUnsubscribeLink(token ?? ""),
    enabled: token !== null,
    retry: false,
    staleTime: Infinity,
  });
}

export function useUnsubscribe(token: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => unsubscribeWithLink(token),
    onSuccess: (state) => queryClient.setQueryData(queryKeys.unsubscribeLink(token), state),
  });
}
