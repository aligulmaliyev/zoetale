"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  addAccessGrant,
  approveWaitlist,
  cancelJob,
  changePassword,
  devLogin,
  disableTotp,
  dismissWaitlist,
  enableTotp,
  deleteUser,
  endUserSessions,
  getAdminMe,
  getAuditLog,
  getAuthConfig,
  getOverview,
  getProject,
  getSecurity,
  getUser,
  listAccessGrants,
  listCosts,
  listJobs,
  listUsers,
  listVideoCosts,
  listWaitlist,
  login,
  loginWithCode,
  reconcileStorage,
  removeAccessGrant,
  setUpTotp,
  signOut,
  updateUser,
  type AccessGrantCreate,
  type AdminUserDelete,
  type AdminUserUpdate,
  type JobFilters,
  type WaitlistStatus,
} from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** Lists that change while the page is open (jobs, the overview) are refreshed this often. */
const LIVE_REFRESH_MS = 10_000;

export function useAuthConfig() {
  return useQuery({
    queryKey: queryKeys.authConfig,
    queryFn: getAuthConfig,
    staleTime: Infinity,
  });
}

export function useAdminMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: getAdminMe,
    retry: false,
  });
}

export function useDevLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: devLogin,
    onSuccess: (me) => queryClient.setQueryData(queryKeys.me, me),
  });
}

/** M40: the password step; a session (the admin is cached) or the code step's challenge. */
export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: login,
    onSuccess: (outcome) => {
      if (outcome.me) queryClient.setQueryData(queryKeys.me, outcome.me);
    },
  });
}

export function useCodeLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: loginWithCode,
    onSuccess: (me) => queryClient.setQueryData(queryKeys.me, me),
  });
}

export function useSecurity() {
  return useQuery({ queryKey: queryKeys.security, queryFn: getSecurity });
}

/** A Security change: the page's settings come back; the session's `must_set_up_totp` may
 * have changed with them. */
function useSecurityMutation<TVariables, TResult>(
  mutationFn: (variables: TVariables) => Promise<TResult>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.security });
      void queryClient.invalidateQueries({ queryKey: queryKeys.me });
    },
  });
}

export function useChangePassword() {
  return useSecurityMutation(changePassword);
}

export function useSetUpTotp() {
  return useSecurityMutation(setUpTotp);
}

export function useEnableTotp() {
  return useSecurityMutation(enableTotp);
}

export function useDisableTotp() {
  return useSecurityMutation(disableTotp);
}

export function useSignOut() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: signOut,
    onSuccess: () => queryClient.clear(),
  });
}

export function useOverview() {
  return useQuery({
    queryKey: queryKeys.overview,
    queryFn: getOverview,
    refetchInterval: LIVE_REFRESH_MS,
  });
}

export function useUsers(query: string, offset: number, filters: Record<string, string> = {}) {
  return useQuery({
    queryKey: queryKeys.users(query, offset, filters),
    queryFn: () => listUsers(query, offset, filters),
    placeholderData: keepPreviousData,
  });
}

export function useUser(userId: string | null) {
  return useQuery({
    queryKey: queryKeys.user(userId ?? ""),
    queryFn: () => getUser(userId ?? ""),
    enabled: userId !== null && userId !== "",
  });
}

export function useUpdateUser(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AdminUserUpdate) => updateUser(userId, body),
    onSuccess: (user) => {
      queryClient.setQueryData(queryKeys.user(userId), user);
      void queryClient.invalidateQueries({ queryKey: queryKeys.user(userId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.usersAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

/** M38 D: count the user's files again; the answer is the user with the new count. */
export function useReconcileStorage(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => reconcileStorage(userId),
    onSuccess: (user) => {
      queryClient.setQueryData(queryKeys.user(userId), user);
      void queryClient.invalidateQueries({ queryKey: queryKeys.user(userId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.usersAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useEndSessions(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => endUserSessions(userId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.user(userId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

/** M51 B: delete the user and all their data; the user goes to "deleting". */
export function useDeleteUser(userId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AdminUserDelete) => deleteUser(userId, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.user(userId) });
      void queryClient.invalidateQueries({ queryKey: queryKeys.usersAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useAccessGrants() {
  return useQuery({ queryKey: queryKeys.grants, queryFn: listAccessGrants });
}

export function useAddAccessGrant() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: AccessGrantCreate) => addAccessGrant(body),
    onSuccess: (grants) => {
      queryClient.setQueryData(queryKeys.grants, grants);
      void queryClient.invalidateQueries({ queryKey: queryKeys.waitlistAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useRemoveAccessGrant() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: removeAccessGrant,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.grants });
      void queryClient.invalidateQueries({ queryKey: queryKeys.waitlistAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useWaitlist(status: WaitlistStatus | null) {
  return useQuery({
    queryKey: queryKeys.waitlist(status),
    queryFn: () => listWaitlist(status),
  });
}

export function useDecideWaitlist() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ requestId, approve }: { requestId: string; approve: boolean }) =>
      approve ? approveWaitlist(requestId) : dismissWaitlist(requestId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.waitlistAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.grants });
      void queryClient.invalidateQueries({ queryKey: queryKeys.overview });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useJobs(filters: JobFilters) {
  return useQuery({
    queryKey: queryKeys.jobs(filters),
    queryFn: () => listJobs(filters),
    placeholderData: keepPreviousData,
    refetchInterval: filters.state === "failed" ? false : LIVE_REFRESH_MS,
  });
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: cancelJob,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.jobsAll });
      void queryClient.invalidateQueries({ queryKey: queryKeys.overview });
      void queryClient.invalidateQueries({ queryKey: queryKeys.audit });
    },
  });
}

export function useProject(projectId: string) {
  return useQuery({
    queryKey: queryKeys.project(projectId),
    queryFn: () => getProject(projectId),
  });
}

export function useCosts(filterQuery: string, offset: number) {
  return useQuery({
    queryKey: queryKeys.costs(filterQuery, offset),
    queryFn: () => listCosts(filterQuery, offset),
    placeholderData: keepPreviousData,
  });
}

export function useVideoCosts(filterQuery: string) {
  return useQuery({
    queryKey: queryKeys.videoCosts(filterQuery),
    queryFn: () => listVideoCosts(filterQuery),
    placeholderData: keepPreviousData,
  });
}

export function useAuditLog() {
  return useQuery({ queryKey: queryKeys.audit, queryFn: getAuditLog });
}
