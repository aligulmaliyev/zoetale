"use client";

import { useQuery } from "@tanstack/react-query";

import { getFeatures, getPlatformStatus, type FeatureKey } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

const STATUS_REFRESH_MS = 60_000;

/** M43: maintenance, paused engines, and announcements (refreshed every minute). */
export function usePlatformStatus() {
  return useQuery({
    queryKey: queryKeys.platformStatus,
    queryFn: getPlatformStatus,
    refetchInterval: STATUS_REFRESH_MS,
    staleTime: STATUS_REFRESH_MS / 2,
  });
}

/**
 * M43: whether a feature is on for the signed-in user. Until the answer arrives (or when it
 * fails) everything counts as on: the server refuses a switched-off feature anyway.
 */
export function useFeature(key: FeatureKey): boolean {
  const features = useQuery({
    queryKey: queryKeys.features,
    queryFn: getFeatures,
    refetchInterval: STATUS_REFRESH_MS,
    staleTime: STATUS_REFRESH_MS / 2,
  });
  return !(features.data?.disabled ?? []).includes(key);
}
