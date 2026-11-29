import type { Locale } from "@/i18n/locales";
import type { Messages } from "@/i18n/messages";
import { ApiError, NetworkError } from "@/lib/api-client";

/** M41: every failure the admin panel can show (the studio's vocabulary, copied), by what it means for the person. */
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
  | "billing_unavailable"
  | "billing_provider"
  | "unknown";

/** What the person can do about it (the components turn these into buttons and links). */
export type ErrorAction = "retry" | "home" | "signIn";

export interface DescribedError {
  kind: ErrorKind;
  title: string;
  body: string;
  actions: ErrorAction[];
  /** The id to quote to support ("Error ID: a1b2c3"), when the server gave one. */
  requestId: string | null;
  /** The page retries by itself (offline, unreachable, unavailable). */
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
}

/** Codes whose own translated text replaces the server's sentence. */
const CODE_KINDS: Record<string, ErrorKind> = {
  internal_error: "server",
  unavailable: "unavailable",
  not_found: "not_found",
  not_signed_in: "session",
  rate_limited: "rate_limited",
  payload_too_large: "too_large",
  validation_error: "validation",
  invalid_input: "validation",
  // M48: payments are switched off (not an outage: it does not retry by itself).
  billing_unavailable: "billing_unavailable",
  // M52: Paddle refused or did not answer; its own sentence (the reason) is the body.
  billing_provider_error: "billing_provider",
};

/** Kinds whose own translated text is always better than the server's sentence. */
const TRANSLATED_KINDS: ReadonlySet<ErrorKind> = new Set([
  "offline",
  "unreachable",
  "server",
  "unavailable",
  "not_found",
  "session",
  "billing_unavailable",
]);

/** Codes whose server sentence is generic (or a raw validation message). */
const GENERIC_CODES: ReadonlySet<string> = new Set(["validation_error", "http_error"]);

/** Kinds that retry by themselves until they recover. */
const SELF_RETRYING: ReadonlySet<ErrorKind> = new Set(["offline", "unreachable", "unavailable"]);

const MAX_RETRY_DELAY_SECONDS = 30;

/** Seconds before retry number `attempt` (0-based): 2, 4, 8, 16, 30, 30, … */
export function retryDelaySeconds(attempt: number): number {
  return Math.min(MAX_RETRY_DELAY_SECONDS, 2 ** (Math.max(0, attempt) + 1));
}

function kindOf(error: unknown, context: ErrorContext): ErrorKind {
  if (error instanceof ApiError) {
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
    case "validation":
    case "conflict":
    case "too_large":
    case "billing_unavailable":
    case "billing_provider":
      return [];
    default:
      return ["retry", "home"];
  }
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
    if (isSpecific && isEnglish) {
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
