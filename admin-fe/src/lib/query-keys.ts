import type { JobFilters, WaitlistStatus } from "@/lib/api-client";

export const queryKeys = {
  authConfig: ["auth-config"] as const,
  health: ["health"] as const,
  me: ["admin-me"] as const,
  security: ["admin-security"] as const,
  overview: ["overview"] as const,
  users: (query: string, offset: number, filters: Record<string, string> = {}) =>
    ["users", query, offset, filters] as const,
  usersAll: ["users"] as const,
  user: (userId: string) => ["user", userId] as const,
  grants: ["access-grants"] as const,
  waitlist: (status: WaitlistStatus | null) => ["waitlist", status] as const,
  waitlistAll: ["waitlist"] as const,
  jobs: (filters: JobFilters) => ["jobs", filters] as const,
  jobsAll: ["jobs"] as const,
  project: (projectId: string) => ["project", projectId] as const,
  costs: (filterQuery: string, offset: number) => ["costs", filterQuery, offset] as const,
  videoCosts: (filterQuery: string) => ["video-costs", filterQuery] as const,
  audit: ["audit-log"] as const,
};
