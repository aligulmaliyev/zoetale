"use client";

import { useQuery } from "@tanstack/react-query";

import { useMessages } from "@/i18n/locale-provider";
import { getHealth } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

export function BackendHealth() {
  const messages = useMessages();
  const { data, isPending, isError } = useQuery({
    queryKey: queryKeys.health,
    queryFn: getHealth,
    retry: false,
  });

  let message: string;
  let tone: string;
  if (isPending) {
    message = messages.health.checking;
    tone = "text-muted";
  } else if (isError) {
    message = messages.health.unreachable;
    tone = "text-danger-strong";
  } else if (!data.is_ffmpeg_available) {
    message = messages.health.ffmpegMissing;
    tone = "text-accent-strong";
  } else {
    message = messages.health.ready;
    tone = "text-success-strong";
  }

  return (
    <p role="status" className={`text-sm font-medium ${tone}`}>
      {message}
    </p>
  );
}
