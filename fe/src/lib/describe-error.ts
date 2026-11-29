import type { Locale } from "@/i18n/locales";
import type { Messages } from "@/i18n/messages";
import { ApiError, NetworkError } from "@/lib/api-client";
import { DEFAULT_CREDIT_COST_USD, formatCredits, toCredits } from "@/lib/credits";
import { formatBytes } from "@/lib/export";

/** M41: every failure the studio can show, by what it means for the person. */
export type ErrorKind =
  | "offline"
  | "unreachable"
  | "server"
  | "unavailable"
  | "not_found"
  | "session"
  | "forbidden"
  | "conflict"
  | "validation"
  | "rate_limited"
  | "too_large"
  | "insufficient_credits"
  | "engine_not_configured"
  | "budget_exceeded"
  | "engine_not_allowed"
  | "storage_quota_exceeded"
  | "storage_full"
  | "cost_changed"
  | "gemini_billing"
  | "maintenance"
  | "feature_disabled"
  | "engine_disabled"
  | "coupon_invalid"
  | "billing_unavailable"
  | "billing_provider"
  | "gift_invalid"
  | "gift_expired"
  | "gift_used"
  | "gift_all_taken"
  | "unknown";

/** What the person can do about it (the components turn these into buttons and links). */
export type ErrorAction = "retry" | "home" | "signIn" | "billing" | "storage";

export interface DescribedError {
  kind: ErrorKind;
  title: string;
  body: string;
  actions: ErrorAction[];
  /** The id to quote to support ("Error ID: a1b2c3"), when the server gave one. */
  requestId: string | null;
  /** The page retries by itself (offline, unreachable, unavailable, storage full). */
  retriesByItself: boolean;
  /** Seconds the server asked to wait (`Retry-After`). */
  retryAfterSeconds: number | null;
  /**
   * The server's own English sentence, when it says more than the translated text and the
   * interface is not English: shown apart ("Details (English)"), never mixed into the body.
   */
  serverText: string | null;
  /** Development only: the endpoint, status, and code. */
  debug: { endpoint: string | null; status: number | null; code: string | null } | null;
}

export interface ErrorContext {
  locale: Locale;
  /** `navigator.onLine` (true on the server). */
  isOnline: boolean;
  isDevelopment: boolean;
  /** M42: dollars per credit (amounts are shown in credits); the server's default if absent. */
  creditCostUsd?: number;
}

/** Codes whose own translated text replaces the server's sentence. */
const CODE_KINDS: Record<string, ErrorKind> = {
  insufficient_credits: "insufficient_credits",
  engine_not_configured: "engine_not_configured",
  budget_exceeded: "budget_exceeded",
  engine_not_allowed: "engine_not_allowed",
  storage_quota_exceeded: "storage_quota_exceeded",
  // M49: the server's disk is nearly full (503, retried after `Retry-After`).
  storage_full: "storage_full",
  cost_changed: "cost_changed",
  gemini_billing: "gemini_billing",
  maintenance: "maintenance",
  feature_disabled: "feature_disabled",
  engine_disabled: "engine_disabled",
  coupon_invalid: "coupon_invalid",
  billing_unavailable: "billing_unavailable",
  // M52: Paddle refused or did not answer (its sentence is English; ours is translated).
  billing_provider_error: "billing_provider",
  gift_invalid: "gift_invalid",
  internal_error: "server",
  unavailable: "unavailable",
  not_found: "not_found",
  not_signed_in: "session",
  rate_limited: "rate_limited",
  payload_too_large: "too_large",
  validation_error: "validation",
  invalid_input: "validation",
};

/** Kinds whose own translated text is always better than the server's sentence. */
const TRANSLATED_KINDS: ReadonlySet<ErrorKind> = new Set([
  "offline",
  "unreachable",
  "server",
  "unavailable",
  "not_found",
  "session",
  "insufficient_credits",
  "engine_not_configured",
  "engine_not_allowed",
  "storage_quota_exceeded",
  "storage_full",
  "cost_changed",
  "gemini_billing",
  "maintenance",
  "feature_disabled",
  "engine_disabled",
  "coupon_invalid",
  "billing_unavailable",
  "billing_provider",
  "gift_invalid",
  "gift_expired",
  "gift_used",
  "gift_all_taken",
]);

/** Codes whose server sentence is generic (or a raw validation message). */
const GENERIC_CODES: ReadonlySet<string> = new Set(["validation_error", "http_error"]);

/** Kinds that retry by themselves until they recover. */
const SELF_RETRYING: ReadonlySet<ErrorKind> = new Set([
  "offline",
  "unreachable",
  "unavailable",
  "storage_full",
]);

const MAX_RETRY_DELAY_SECONDS = 30;

/** Seconds before retry number `attempt` (0-based): 2, 4, 8, 16, 30, 30, … */
export function retryDelaySeconds(attempt: number): number {
  return Math.min(MAX_RETRY_DELAY_SECONDS, 2 ** (Math.max(0, attempt) + 1));
}

/** M47: `409 gift_unavailable`'s `details.reason`, by what it means for the person. */
const GIFT_REASONS: Record<string, ErrorKind> = {
  gift_paused: "gift_expired",
  gift_expired: "gift_expired",
  gift_already_claimed: "gift_used",
  gift_not_for_admins: "gift_used",
  gift_all_taken: "gift_all_taken",
};

function kindOf(error: unknown, context: ErrorContext): ErrorKind {
  if (error instanceof ApiError) {
    if (error.code === "gift_unavailable") {
      const reason = typeof error.details.reason === "string" ? error.details.reason : "";
      return GIFT_REASONS[reason] ?? "gift_expired";
    }
    const known = CODE_KINDS[error.code];
    if (known) {
      return known;
    }
    if (!error.hasEnvelope && error.status >= 500) {
      // The proxy answered for a backend that is not there.
      return "unreachable";
    }
    if (error.status === 502 || error.status === 504) {
      return "unreachable";
    }
    if (error.status === 503) {
      return "unavailable";
    }
    if (error.status >= 500) {
      return "server";
    }
    if (error.status === 404) {
      return "not_found";
    }
    if (error.status === 401) {
      return "session";
    }
    if (error.status === 403) {
      return "forbidden";
    }
    if (error.status === 409) {
      return "conflict";
    }
    if (error.status === 422 || error.status === 400) {
      return "validation";
    }
    if (error.status === 413) {
      return "too_large";
    }
    if (error.status === 429) {
      return "rate_limited";
    }
    return "unknown";
  }
  if (error instanceof TypeError) {
    return context.isOnline ? "unreachable" : "offline";
  }
  return "unknown";
}

function actionsFor(kind: ErrorKind): ErrorAction[] {
  switch (kind) {
    case "not_found":
    case "forbidden":
      return ["home"];
    case "session":
      return ["signIn"];
    case "insufficient_credits":
      return ["billing"];
    case "storage_quota_exceeded":
      return ["storage"];
    case "validation":
    case "conflict":
    case "budget_exceeded":
    case "engine_not_allowed":
    case "engine_not_configured":
    case "cost_changed":
    case "too_large":
    case "maintenance":
    case "feature_disabled":
    case "engine_disabled":
    case "coupon_invalid":
    case "billing_unavailable":
    case "gift_invalid":
    case "gift_expired":
    case "gift_used":
    case "gift_all_taken":
      return [];
    default:
      return ["retry", "home"];
  }
}

/** M43: the paused engine and the admin's reason (the reason is the admin's own words). */
function engineDisabledBody(error: ApiError, messages: Messages): string | null {
  const engine = typeof error.details.engine === "string" ? error.details.engine : null;
  const reason = typeof error.details.reason === "string" ? error.details.reason.trim() : "";
  if (!engine) return null;
  const name = messages.platform.engineNames[engine] ?? engine;
  return messages.platform.engineDisabledBody(
    name,
    reason ? (/[.!?]$/.test(reason) ? reason : `${reason}.`) : "",
  );
}

/** Turns any failure into a title, a body, and what to do, in the interface language. */
export function describeError(
  error: unknown,
  messages: Messages,
  context: ErrorContext,
): DescribedError {
  const kind = kindOf(error, context);
  const text = messages.errorStates;
  const apiError = error instanceof ApiError ? error : null;
  const isEnglish = context.locale === "en";
  let { title, body } = text.kinds[kind];
  let serverText: string | null = null;

  if (apiError && apiError.hasEnvelope && apiError.message) {
    // The server's sentence names the exact reason (a 409 `invalid_transition` carries many
    // precise ones); in English it is the body, otherwise it is offered apart.
    const isSpecific = !TRANSLATED_KINDS.has(kind) && !GENERIC_CODES.has(apiError.code);
    const fromNumbers =
      kind === "budget_exceeded"
        ? budgetBody(apiError, messages, context)
        : kind === "storage_quota_exceeded"
          ? storageBody(apiError, messages)
          : kind === "insufficient_credits"
            ? creditsBody(apiError, messages, context)
            : kind === "engine_disabled"
              ? engineDisabledBody(apiError, messages)
              : null;
    if (fromNumbers) {
      body = fromNumbers;
    } else if (isSpecific && isEnglish) {
      body = apiError.message;
    } else if (isSpecific) {
      serverText = apiError.message;
    }
  }
  if (kind === "unreachable" && context.isDevelopment) {
    body = `${body} ${text.unreachableDevelopment}`;
  }
  if (kind === "unknown" && !apiError && error instanceof Error && error.message && isEnglish) {
    body = error.message;
  }
  if (title === body) {
    title = text.kinds.unknown.title;
  }

  const endpoint =
    apiError?.endpoint ?? (error instanceof NetworkError ? error.endpoint : null) ?? null;
  return {
    kind,
    title,
    body,
    actions: actionsFor(kind),
    requestId: apiError?.requestId ?? null,
    retriesByItself: SELF_RETRYING.has(kind),
    retryAfterSeconds: apiError?.retryAfterSeconds ?? null,
    serverText,
    debug: context.isDevelopment
      ? { endpoint, status: apiError?.status ?? null, code: apiError?.code ?? null }
      : null,
  };
}

/** "This would cost about 100 credits, but only 25 of the series' 1,250 credit limit is left." */
function budgetBody(error: ApiError, messages: Messages, context: ErrorContext): string | null {
  const { estimate_usd: estimate, remaining_usd: remaining, limit_usd: limit } = error.details;
  if (typeof estimate !== "number" || typeof remaining !== "number" || typeof limit !== "number") {
    return null;
  }
  const credits = (usd: number) =>
    formatCredits(toCredits(usd, context.creditCostUsd ?? DEFAULT_CREDIT_COST_USD), context.locale);
  return messages.errors.budgetExceeded(credits(estimate), credits(remaining), credits(limit));
}

/** M42: "This needs 120 credits; 30 are available." */
function creditsBody(error: ApiError, messages: Messages, context: ErrorContext): string | null {
  const { needed, available } = error.details;
  if (typeof needed !== "number" || typeof available !== "number") {
    return null;
  }
  return messages.errors.insufficientCredits(
    formatCredits(needed, context.locale),
    formatCredits(available, context.locale),
  );
}

/** "You are using 10.2 GB of your 10 GB." */
function storageBody(error: ApiError, messages: Messages): string | null {
  const { used_bytes: used, limit_bytes: limit } = error.details;
  if (typeof used !== "number" || typeof limit !== "number") {
    return null;
  }
  return messages.errors.storageFull(formatBytes(used), formatBytes(limit));
}
