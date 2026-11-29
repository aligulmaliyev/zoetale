import type { components } from "@/types/api";

type Schemas = components["schemas"];

export type MeRead = Schemas["AdminMeRead"];
export type AdminLoginRead = Schemas["AdminLoginRead"];
export type AdminSecurityRead = Schemas["AdminSecurityRead"];
export type TotpSetupRead = Schemas["TotpSetupRead"];
export type AuthConfigRead = Schemas["AuthConfigRead"];
export type AdminOverview = Schemas["AdminOverview"];
export type SpendLine = Schemas["SpendLine"];
export type EngineStatus = Schemas["EngineStatus"];
export type DiskRead = Schemas["DiskRead"];
export type KindSpend = Schemas["KindSpend"];
export type AdminUserRow = Schemas["AdminUserRow"];
export type AdminUserList = Schemas["AdminUserList"];
export type AdminUserDetail = Schemas["AdminUserDetail"];
export type AdminUserUpdate = Schemas["AdminUserUpdate"];
export type AdminUserDelete = Schemas["AdminUserDelete"];
export type AccessGrantRead = Schemas["AccessGrantRead"];
export type AccessGrantCreate = Schemas["AccessGrantCreate"];
export type WaitlistRead = Schemas["WaitlistRead"];
export type WaitlistStatus = Schemas["WaitlistStatus"];
export type AdminJobRead = Schemas["AdminJobRead"];
export type AdminJobList = Schemas["AdminJobList"];
export type AdminProjectRead = Schemas["AdminProjectRead"];
export type AdminSceneRead = Schemas["AdminSceneRead"];
export type CostRow = Schemas["CostRow"];
export type CostList = Schemas["CostList"];
export type DailyCost = Schemas["DailyCost"];
export type VideoCost = Schemas["VideoCost"];
export type VideoCostList = Schemas["VideoCostList"];
export type AuditEntryRead = Schemas["AuditEntryRead"];
export type AuditLog = Schemas["AuditLog"];
export type CostKind = Schemas["CostKind"];
export type JobStatus = Schemas["JobStatus"];
export type JobType = Schemas["JobType"];
export type ProjectStage = Schemas["ProjectStage"];
export type ProjectFormat = Schemas["ProjectFormat"];
export type UserRole = Schemas["UserRole"];
export type UserStatus = Schemas["UserStatus"];
export type JobProvider = AdminJobRead["provider"];
export type JobState = "active" | "failed" | "all";

interface ErrorEnvelope {
  error: { code: string; message: string; details: Record<string, unknown> };
}

/** M41: what else is known about a failed request (for the error ID and the dev details). */
export interface ApiErrorContext {
  /** The request's id (`details.request_id` or the `X-Request-ID` header). */
  requestId?: string | null;
  /** Seconds from `Retry-After` (429, 503). */
  retryAfterSeconds?: number | null;
  /** "GET /projects/…": shown only in development. */
  endpoint?: string | null;
  /** False when the answer was not our error envelope (e.g. the proxy's own 500). */
  hasEnvelope?: boolean;
}

export class ApiError extends Error {
  readonly requestId: string | null;
  readonly retryAfterSeconds: number | null;
  readonly endpoint: string | null;
  readonly hasEnvelope: boolean;

  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
    context: ApiErrorContext = {},
  ) {
    super(message);
    this.name = "ApiError";
    const fromDetails = typeof details.request_id === "string" ? details.request_id : null;
    this.requestId = context.requestId ?? fromDetails;
    this.retryAfterSeconds = context.retryAfterSeconds ?? null;
    this.endpoint = context.endpoint ?? null;
    this.hasEnvelope = context.hasEnvelope ?? true;
  }
}

/** M41: `fetch` rejected (no answer at all). A `TypeError` like fetch's own, so every
 * existing network check still recognises it. */
export class NetworkError extends TypeError {
  constructor(
    readonly endpoint: string,
    readonly reason: unknown,
  ) {
    super(reason instanceof Error ? reason.message : "Network request failed");
    this.name = "NetworkError";
  }
}

/** `Retry-After` in whole seconds (only the delta-seconds form is used by our server). */
export function parseRetryAfter(value: string | null): number | null {
  if (value === null || !/^\d+$/.test(value.trim())) {
    return null;
  }
  return Number(value.trim());
}

export function getApiBaseUrl(): string {
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;
  if (!baseUrl) {
    throw new Error("NEXT_PUBLIC_API_BASE_URL is not set. Copy .env.example to .env.");
  }
  return baseUrl;
}

function isErrorEnvelope(body: unknown): body is ErrorEnvelope {
  return (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof (body as ErrorEnvelope).error?.message === "string"
  );
}

/** The admin session's CSRF token cookie (readable by the page; `__Host-` in production). The
 * studio's own `csrf` cookie is never sent from here. */
const CSRF_COOKIES = ["__Host-admin_csrf", "admin_csrf"];
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** The CSRF token to echo in `X-CSRF-Token`, from the page's cookies; null without one. */
export function readCsrfToken(cookie: string): string | null {
  const values = new Map(
    cookie
      .split(";")
      .map((part) => part.trim().split("="))
      .filter((pair) => pair.length >= 2)
      .map(([name, ...rest]) => [name ?? "", decodeURIComponent(rest.join("="))] as const),
  );
  for (const name of CSRF_COOKIES) {
    const value = values.get(name);
    if (value) {
      return value;
    }
  }
  return null;
}

let onSessionProblem: () => void = () => undefined;

/**
 * The panel's reaction to an answer that may mean "signed out": a 401, or a 404 from an
 * admin route (every admin route answers 404 to anyone without a live admin session). The
 * gate checks the session again and only then sends the browser to sign in, so a 404 for a
 * missing row stays an ordinary error.
 */
export function setSessionProblemHandler(handler: () => void): () => void {
  onSessionProblem = handler;
  return () => {
    onSessionProblem = () => undefined;
  };
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  const csrf =
    !SAFE_METHODS.has(method) && typeof document !== "undefined"
      ? readCsrfToken(document.cookie)
      : null;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    ...(init?.headers as Record<string, string> | undefined),
  };
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      credentials: "same-origin",
      headers,
    });
  } catch (error) {
    // M41: the request never got an answer (offline, or nothing listens); keep where it went.
    throw new NetworkError(`${method} ${path}`, error);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    // M40: 403 `totp_required` (ADMIN_REQUIRE_TOTP, no authenticator code yet): the gate
    // reads the session again and sends the admin to the Security page.
    const isTotpRequired =
      response.status === 403 && isErrorEnvelope(body) && body.error.code === "totp_required";
    if (
      response.status === 401 ||
      isTotpRequired ||
      (response.status === 404 && path.startsWith("/admin/"))
    ) {
      if (!path.startsWith("/auth/")) {
        onSessionProblem();
      }
    }
    const context: ApiErrorContext = {
      requestId: response.headers.get("X-Request-ID"),
      retryAfterSeconds: parseRetryAfter(response.headers.get("Retry-After")),
      endpoint: `${method} ${path}`,
    };
    if (isErrorEnvelope(body)) {
      const { code, message, details } = body.error;
      throw new ApiError(response.status, code, message, details, context);
    }
    throw new ApiError(
      response.status,
      "http_error",
      `Request failed (${response.status})`,
      {},
      {
        ...context,
        hasEnvelope: false,
      },
    );
  }
  return body as T;
}

/** `?a=1&b=2` from the values that are set (empty strings and nulls are left out); `""`
 * when none is. */
export function queryString(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text === "" ? "" : `?${text}`;
}

// --- Sign-in ------------------------------------------------------------------------------

export function getAuthConfig(): Promise<AuthConfigRead> {
  return apiRequest<AuthConfigRead>("/auth/config");
}

/** The admin signed in to the panel (401 without an admin session on this origin). */
export function getAdminMe(): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/admin/me");
}

/** M40: the password step: signed in (`me`), or the code step's `challenge` next. */
export function login(body: { email: string; password: string }): Promise<AdminLoginRead> {
  return apiRequest<AdminLoginRead>("/auth/admin/login", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** M40: the code step: the challenge from the password step and a 6-digit code. */
export function loginWithCode(body: { challenge: string; code: string }): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/admin/login/totp", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function getSecurity(): Promise<AdminSecurityRead> {
  return apiRequest<AdminSecurityRead>("/auth/admin/security");
}

/** Every other admin session of this admin ends. */
export function changePassword(body: {
  current_password: string | null;
  new_password: string;
}): Promise<AdminSecurityRead> {
  return apiRequest<AdminSecurityRead>("/auth/admin/password", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function setUpTotp(): Promise<TotpSetupRead> {
  return apiRequest<TotpSetupRead>("/auth/admin/totp/setup", { method: "POST" });
}

export function enableTotp(code: string): Promise<AdminSecurityRead> {
  return apiRequest<AdminSecurityRead>("/auth/admin/totp/enable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function disableTotp(body: { password: string; code: string }): Promise<AdminSecurityRead> {
  return apiRequest<AdminSecurityRead>("/auth/admin/totp/disable", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Development only: an admin session by email (403 `no_access` for anyone else). */
export function devLogin(email: string): Promise<MeRead> {
  return apiRequest<MeRead>("/auth/admin/dev-login", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function signOut(): Promise<void> {
  return apiRequest<void>("/auth/admin/logout", { method: "POST" });
}

// --- Overview and users -------------------------------------------------------------------

export function getOverview(): Promise<AdminOverview> {
  return apiRequest<AdminOverview>("/admin/overview");
}

/** M43: `filters` are the list's other filters (plan, status, tag, credits, spend, sign-up dates). */
export function listUsers(
  query: string,
  offset: number,
  filters: Record<string, string> = {},
): Promise<AdminUserList> {
  return apiRequest<AdminUserList>(`/admin/users${queryString({ ...filters, q: query, offset })}`);
}

export function getUser(userId: string): Promise<AdminUserDetail> {
  return apiRequest<AdminUserDetail>(`/admin/users/${userId}`);
}

export function updateUser(userId: string, body: AdminUserUpdate): Promise<AdminUserDetail> {
  return apiRequest<AdminUserDetail>(`/admin/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

/** Count the user's stored files again now (M38 D). */
export function reconcileStorage(userId: string): Promise<AdminUserDetail> {
  return apiRequest<AdminUserDetail>(`/admin/users/${userId}/storage/reconcile`, {
    method: "POST",
  });
}

export function endUserSessions(userId: string): Promise<void> {
  return apiRequest<void>(`/admin/users/${userId}/sessions/end`, {
    method: "POST",
  });
}

/** M51 B: delete the user and all their data (the same deletion as the user's own). */
export function deleteUser(userId: string, body: AdminUserDelete): Promise<void> {
  return apiRequest<void>(`/admin/users/${userId}/delete`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

// --- Access ---------------------------------------------------------------------------------

export function listAccessGrants(): Promise<AccessGrantRead[]> {
  return apiRequest<AccessGrantRead[]>("/admin/access-grants");
}

export function addAccessGrant(body: AccessGrantCreate): Promise<AccessGrantRead[]> {
  return apiRequest<AccessGrantRead[]>("/admin/access-grants", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function removeAccessGrant(grantId: string): Promise<void> {
  return apiRequest<void>(`/admin/access-grants/${grantId}`, {
    method: "DELETE",
  });
}

export function listWaitlist(status: WaitlistStatus | null): Promise<WaitlistRead[]> {
  return apiRequest<WaitlistRead[]>(`/admin/waitlist${queryString({ status })}`);
}

export function approveWaitlist(requestId: string): Promise<void> {
  return apiRequest<void>(`/admin/waitlist/${requestId}/approve`, {
    method: "POST",
  });
}

export function dismissWaitlist(requestId: string): Promise<void> {
  return apiRequest<void>(`/admin/waitlist/${requestId}/dismiss`, {
    method: "POST",
  });
}

// --- Jobs and projects ----------------------------------------------------------------------

export interface JobFilters {
  state: JobState;
  jobType: JobType | null;
  provider: JobProvider | null;
  userId: string | null;
}

export function listJobs(filters: JobFilters): Promise<AdminJobList> {
  return apiRequest<AdminJobList>(
    `/admin/jobs${queryString({
      state: filters.state,
      job_type: filters.jobType,
      provider: filters.provider,
      user_id: filters.userId,
    })}`,
  );
}

export function cancelJob(jobId: string): Promise<AdminJobRead> {
  return apiRequest<AdminJobRead>(`/admin/jobs/${jobId}/cancel`, {
    method: "POST",
  });
}

export function getProject(projectId: string): Promise<AdminProjectRead> {
  return apiRequest<AdminProjectRead>(`/admin/projects/${projectId}`);
}

// --- Costs and audit ------------------------------------------------------------------------

export function listCosts(filterQuery: string, offset: number): Promise<CostList> {
  const separator = filterQuery === "" ? "?" : "&";
  const page = offset > 0 ? `${separator}offset=${offset}` : "";
  return apiRequest<CostList>(`/admin/costs${filterQuery}${page}`);
}

export function listVideoCosts(filterQuery: string): Promise<VideoCostList> {
  return apiRequest<VideoCostList>(`/admin/costs/per-video${filterQuery}`);
}

export function getAuditLog(): Promise<AuditLog> {
  return apiRequest<AuditLog>("/admin/audit-log");
}

/** M41: the connection banner's probe (public, no session). */
export function getHealth(): Promise<{ status: string }> {
  return apiRequest<{ status: string }>("/health");
}
