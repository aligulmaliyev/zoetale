"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  confirmAge,
  devLogin,
  getAuthConfig,
  getMe,
  signOut,
  signOutEverywhere,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** The signed-in user; a 401 (signed out) is an answer, not something to retry. */
export function useMe() {
  return useQuery({ queryKey: queryKeys.me, queryFn: getMe, retry: false });
}

export function useAuthConfig() {
  return useQuery({ queryKey: queryKeys.authConfig, queryFn: getAuthConfig, staleTime: Infinity });
}

export function useDevLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: devLogin,
    onSuccess: (me) => queryClient.setQueryData(queryKeys.me, me),
  });
}

export function useConfirmAge() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: confirmAge,
    onSuccess: (me) => queryClient.setQueryData(queryKeys.me, me),
  });
}

/** Sign out here (`everywhere`: every device); everything cached belongs to the user and
 * is dropped. */
export function useSignOut() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (everywhere: boolean) => (everywhere ? signOutEverywhere() : signOut()),
    onSuccess: () => queryClient.clear(),
  });
}
