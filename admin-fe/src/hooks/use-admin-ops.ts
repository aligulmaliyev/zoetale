"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryKey,
} from "@tanstack/react-query";

import * as api from "@/lib/admin-ops";
import type {
  EmailKind,
  EmailLogFilters,
  SubscriptionFilters,
  TransactionFilters,
} from "@/lib/admin-ops";

/** M43 query keys: every key starts with "ops", so a change can refresh what it touched. */
export const opsKeys = {
  revenue: ["ops", "revenue"] as const,
  catalog: ["ops", "catalog"] as const,
  subscriptions: (filters: SubscriptionFilters) => ["ops", "subscriptions", filters] as const,
  subscription: (id: string) => ["ops", "subscription", id] as const,
  transactions: (filters: TransactionFilters) => ["ops", "transactions", filters] as const,
  credits: (userId: string) => ["ops", "credits", userId] as const,
  coupons: ["ops", "coupons"] as const,
  gifts: ["ops", "gifts"] as const,
  giftClaims: (giftId: string) => ["ops", "gifts", giftId, "claims"] as const,
  profile: (userId: string) => ["ops", "profile", userId] as const,
  work: (userId: string) => ["ops", "work", userId] as const,
  flags: ["ops", "flags"] as const,
  engines: ["ops", "engines"] as const,
  announcements: ["ops", "announcements"] as const,
  notifications: ["ops", "notifications"] as const,
  giftEarlyUsers: (giftId: string) => ["ops", "gifts", giftId, "early-users"] as const,
  maintenance: ["ops", "maintenance"] as const,
  spendAlerts: ["ops", "spend-alerts"] as const,
  invites: ["ops", "invites"] as const,
  providers: ["ops", "providers"] as const,
  health: ["ops", "health"] as const,
  analytics: ["ops", "analytics"] as const,
  content: ["ops", "content"] as const,
  emailTemplates: ["ops", "emails", "templates"] as const,
  emailPreview: (kind: EmailKind) => ["ops", "emails", "preview", kind] as const,
  emails: (filters: EmailLogFilters) => ["ops", "emails", "log", filters] as const,
  search: (query: string) => ["ops", "search", query] as const,
};

const HEALTH_REFRESH_MS = 30_000;
const PROVIDERS_REFRESH_MS = 60_000;

/** A change: after it, the listed queries (and the users list, which shows plans and
 * credits) are fetched again. */
function useOpsMutation<TVariables, TResult>(
  mutationFn: (variables: TVariables) => Promise<TResult>,
  refresh: readonly QueryKey[],
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      for (const key of refresh) void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["users"] });
      void queryClient.invalidateQueries({ queryKey: ["audit-log"] });
    },
  });
}

export const useRevenue = () => useQuery({ queryKey: opsKeys.revenue, queryFn: api.getRevenue });
export const useCatalog = () => useQuery({ queryKey: opsKeys.catalog, queryFn: api.getCatalog });

export function useCatalogChange<TVariables>(
  mutationFn: (variables: TVariables) => Promise<api.AdminCatalogRead>,
) {
  return useOpsMutation(mutationFn, [opsKeys.catalog, opsKeys.revenue]);
}

export const useSubscriptions = (filters: SubscriptionFilters) =>
  useQuery({
    queryKey: opsKeys.subscriptions(filters),
    queryFn: () => api.listSubscriptions(filters),
    placeholderData: keepPreviousData,
  });

export const useSubscription = (id: string) =>
  useQuery({ queryKey: opsKeys.subscription(id), queryFn: () => api.getSubscription(id) });

export const useSubscriptionAction = (id: string) =>
  useOpsMutation(
    (body: api.SubscriptionActionRequest) => api.actOnSubscription(id, body),
    [["ops", "subscription"], ["ops", "subscriptions"], ["ops", "transactions"], opsKeys.revenue],
  );

export const useTransactions = (filters: TransactionFilters) =>
  useQuery({
    queryKey: opsKeys.transactions(filters),
    queryFn: () => api.listTransactions(filters),
    placeholderData: keepPreviousData,
  });

export const useRefund = () =>
  useOpsMutation(
    ({ id, amountUsd }: { id: string; amountUsd: string | null }) =>
      api.refundTransaction(id, amountUsd),
    [["ops", "transactions"], ["ops", "subscription"], ["ops", "credits"], opsKeys.revenue],
  );

export const useUserCredits = (userId: string) =>
  useQuery({ queryKey: opsKeys.credits(userId), queryFn: () => api.getUserCredits(userId) });

export const useChangeCredits = (userId: string) =>
  useOpsMutation(
    ({ direction, ...body }: { direction: "grant" | "deduct"; credits: number; reason: string }) =>
      api.changeCredits(userId, direction, body),
    [opsKeys.credits(userId), opsKeys.profile(userId)],
  );

export const useBulkGrant = () => useOpsMutation(api.bulkGrant, [["ops", "credits"]]);
export const useCheckLedger = () => useMutation({ mutationFn: api.checkLedger });

export const useCoupons = () => useQuery({ queryKey: opsKeys.coupons, queryFn: api.listCoupons });
export function useCouponChange<TVariables>(
  mutationFn: (variables: TVariables) => Promise<unknown>,
) {
  return useOpsMutation(mutationFn, [opsKeys.coupons]);
}

export const useGifts = () => useQuery({ queryKey: opsKeys.gifts, queryFn: api.listGifts });
export const useGiftClaims = (giftId: string) =>
  useQuery({ queryKey: opsKeys.giftClaims(giftId), queryFn: () => api.listGiftClaims(giftId) });
export function useGiftChange<TVariables>(mutationFn: (variables: TVariables) => Promise<unknown>) {
  return useOpsMutation(mutationFn, [opsKeys.gifts]);
}
/** M51 A: the early-user switch's preview, fetched while the switch is shown on. */
export const useGiftEarlyUsers = (giftId: string, isEnabled: boolean) =>
  useQuery({
    queryKey: opsKeys.giftEarlyUsers(giftId),
    queryFn: () => api.getGiftEarlyUsers(giftId),
    enabled: isEnabled,
  });

export const useUserProfile = (userId: string) =>
  useQuery({ queryKey: opsKeys.profile(userId), queryFn: () => api.getUserProfile(userId) });

export function useProfileChange<TVariables>(
  userId: string,
  mutationFn: (variables: TVariables) => Promise<api.AdminUserProfile>,
) {
  return useOpsMutation(mutationFn, [opsKeys.profile(userId), ["user", userId]]);
}

/** Opening the list is audited (`user.work_viewed`), so it is fetched on request only. */
export const useUserWork = (userId: string, isOpen: boolean) =>
  useQuery({
    queryKey: opsKeys.work(userId),
    queryFn: () => api.getUserWork(userId),
    enabled: isOpen,
    staleTime: Infinity,
  });

export const useFlags = () => useQuery({ queryKey: opsKeys.flags, queryFn: api.listFlags });
export const useUpdateFlag = () =>
  useOpsMutation(
    ({ key, body }: { key: api.FeatureKey; body: api.FeatureFlagUpdate }) =>
      api.updateFlag(key, body),
    [opsKeys.flags],
  );

export const useEngines = () => useQuery({ queryKey: opsKeys.engines, queryFn: api.listEngines });
export const useUpdateEngine = () =>
  useOpsMutation(
    ({ engine, ...body }: { engine: api.EngineName; is_enabled: boolean; reason: string }) =>
      api.updateEngine(engine, body),
    [opsKeys.engines, opsKeys.providers],
  );

export const useAnnouncements = () =>
  useQuery({ queryKey: opsKeys.announcements, queryFn: api.listAnnouncements });
export function useAnnouncementChange<TVariables>(
  mutationFn: (variables: TVariables) => Promise<api.AnnouncementAdminRead[]>,
) {
  return useOpsMutation(mutationFn, [opsKeys.announcements]);
}

export const useNotificationsAdmin = () =>
  useQuery({ queryKey: opsKeys.notifications, queryFn: api.listNotifications });
export function useNotificationChange<TVariables>(
  mutationFn: (variables: TVariables) => Promise<api.AdminNotificationRead>,
) {
  return useOpsMutation(mutationFn, [opsKeys.notifications]);
}

export const useMaintenance = () =>
  useQuery({ queryKey: opsKeys.maintenance, queryFn: api.getMaintenance });
export const useSetMaintenance = () => useOpsMutation(api.setMaintenance, [opsKeys.maintenance]);

export const useSpendAlerts = () =>
  useQuery({ queryKey: opsKeys.spendAlerts, queryFn: api.getSpendAlerts });
export const useSetSpendAlerts = () =>
  useOpsMutation(api.setSpendAlerts, [opsKeys.spendAlerts, opsKeys.providers]);

export const useInvites = () => useQuery({ queryKey: opsKeys.invites, queryFn: api.listInvites });
export const useCreateInvites = () => useOpsMutation(api.createInvites, [opsKeys.invites]);
export const useDeleteInvite = () => useOpsMutation(api.deleteInvite, [opsKeys.invites]);
export const useApproveOldest = () => useOpsMutation(api.approveOldest, [["waitlist"]]);

export const useProviders = () =>
  useQuery({
    queryKey: opsKeys.providers,
    queryFn: api.getProviders,
    refetchInterval: PROVIDERS_REFRESH_MS,
  });

export const useOpsHealth = () =>
  useQuery({
    queryKey: opsKeys.health,
    queryFn: api.getOpsHealth,
    refetchInterval: HEALTH_REFRESH_MS,
  });

export const useAnalytics = () =>
  useQuery({ queryKey: opsKeys.analytics, queryFn: api.getAnalytics });
export const useContent = () => useQuery({ queryKey: opsKeys.content, queryFn: api.getContent });

export const useEmailTemplates = () =>
  useQuery({ queryKey: opsKeys.emailTemplates, queryFn: api.listEmailTemplates });
export const useEmailPreview = (kind: EmailKind | null) =>
  useQuery({
    queryKey: opsKeys.emailPreview(kind ?? "welcome"),
    queryFn: () => api.previewEmail(kind ?? "welcome"),
    enabled: kind !== null,
  });
export const useEmails = (filters: EmailLogFilters) =>
  useQuery({
    queryKey: opsKeys.emails(filters),
    queryFn: () => api.listEmails(filters),
    placeholderData: keepPreviousData,
  });
/** A test email to the signed-in admin; the log shows it next. */
export const useSendTestEmail = () => useOpsMutation(api.sendTestEmail, [["ops", "emails", "log"]]);

export const useSearch = (query: string) =>
  useQuery({
    queryKey: opsKeys.search(query),
    queryFn: () => api.search(query),
    enabled: query.trim().length >= 2,
    placeholderData: keepPreviousData,
  });
