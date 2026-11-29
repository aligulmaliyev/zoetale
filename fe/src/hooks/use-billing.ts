"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  cancelSubscription,
  changePlan,
  claimGift,
  completeFakeCheckout,
  getAvailableGift,
  getBillingMe,
  getCatalog,
  getCheckout,
  getPortalUrl,
  listCreditEntries,
  listTransactions,
  redeemGift,
  resumeSubscription,
  startCheckout,
  type FakeCheckoutOutcome,
} from "@/lib/api-client";
import { DEFAULT_CREDIT_COST_USD } from "@/lib/credits";
import { queryKeys } from "@/lib/query-keys";

/** The plans, packs, and the credit's price (changes rarely: kept for 10 minutes). */
export function useCatalog() {
  return useQuery({ queryKey: queryKeys.catalog, queryFn: getCatalog, staleTime: 600_000 });
}

/** Dollars per credit; the server's default until the catalog has loaded. */
export function useCreditCost(): number {
  const { data } = useCatalog();
  const value = data ? Number(data.credit_cost_usd) : NaN;
  return value > 0 ? value : DEFAULT_CREDIT_COST_USD;
}

/** The user's plan, subscription, and credits; refreshed while work runs (it holds credits). */
export function useBillingMe() {
  return useQuery({
    queryKey: queryKeys.billingMe,
    queryFn: getBillingMe,
    refetchInterval: 15_000,
  });
}

export function useTransactions() {
  return useQuery({ queryKey: queryKeys.transactions, queryFn: listTransactions });
}

export function useCreditEntries() {
  return useQuery({ queryKey: queryKeys.creditEntries, queryFn: listCreditEntries });
}

export function useCheckout(checkoutId: string) {
  return useQuery({
    queryKey: queryKeys.checkout(checkoutId),
    queryFn: () => getCheckout(checkoutId),
    // A Paddle checkout completes through its webhook: poll while it is open.
    refetchInterval: (query) => (query.state.data?.status === "open" ? 2_000 : false),
  });
}

async function refreshBilling(queryClient: ReturnType<typeof useQueryClient>) {
  await queryClient.invalidateQueries({ queryKey: ["billing"] });
}

export function useStartCheckout() {
  return useMutation({ mutationFn: startCheckout });
}

export function useCompleteFakeCheckout(checkoutId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (outcome: FakeCheckoutOutcome) => completeFakeCheckout(checkoutId, outcome),
    onSuccess: async (checkout) => {
      queryClient.setQueryData(queryKeys.checkout(checkoutId), checkout);
      await refreshBilling(queryClient);
    },
  });
}

export function useChangePlan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: changePlan,
    onSuccess: async (change) => {
      queryClient.setQueryData(queryKeys.billingMe, change.billing);
      await refreshBilling(queryClient);
    },
  });
}

export function useCancelSubscription() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: cancelSubscription,
    onSuccess: async (billing) => {
      queryClient.setQueryData(queryKeys.billingMe, billing);
      await refreshBilling(queryClient);
    },
  });
}

export function useResumeSubscription() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: resumeSubscription,
    onSuccess: async (billing) => {
      queryClient.setQueryData(queryKeys.billingMe, billing);
      await refreshBilling(queryClient);
    },
  });
}

export function useOpenPortal() {
  return useMutation({ mutationFn: getPortalUrl });
}

/** M47: the gift offered to the signed-in user (none for admins). */
export function useAvailableGift(isEnabled = true) {
  return useQuery({
    queryKey: queryKeys.availableGift,
    queryFn: getAvailableGift,
    enabled: isEnabled,
    staleTime: 60_000,
  });
}

/** M47: accept the offered gift. */
export function useClaimGift() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: claimGift,
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.availableGift });
      await refreshBilling(queryClient);
    },
  });
}

/** M47: redeem a gift code. */
export function useRedeemGift() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: redeemGift,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.availableGift });
      await refreshBilling(queryClient);
    },
  });
}
