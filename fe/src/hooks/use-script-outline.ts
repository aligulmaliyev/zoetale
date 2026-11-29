"use client";

import { useQuery } from "@tanstack/react-query";

import { getScriptOutline } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";

/** M33: the story outline of the project's current script (null when it has none). */
export function useScriptOutline(projectId: string) {
  return useQuery({
    queryKey: queryKeys.scriptOutline(projectId),
    queryFn: () => getScriptOutline(projectId),
  });
}
