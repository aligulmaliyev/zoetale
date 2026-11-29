import type { Messages } from "@/i18n/messages";
import { ApiError } from "@/lib/api-client";
import { describeError } from "@/lib/describe-error";

export interface ReadableError {
  title: string | null;
  message: string;
}

/** `fetch` rejects with a TypeError when the server cannot be reached at all. */
export function isNetworkError(error: unknown): boolean {
  if (error instanceof ApiError) {
    // M41: the proxy's own answer for a backend that is not there.
    return (!error.hasEnvelope && error.status >= 500) || [502, 504].includes(error.status);
  }
  return error instanceof TypeError;
}

/** Turns any thrown value into text a person can read, for an action that failed (M41: the
 * same vocabulary as the page and section error states, `describeError`). */
export function toReadableError(error: unknown, messages: Messages): ReadableError {
  const described = describeError(error, messages, {
    locale: messages.localeCode === "az" ? "az" : "en",
    isOnline: typeof navigator === "undefined" ? true : navigator.onLine,
    isDevelopment: process.env.NODE_ENV === "development",
  });
  if (described.kind === "not_found") {
    // An action's target, not the page: "This item no longer exists."
    return { title: null, message: messages.errors.notFound };
  }
  return { title: described.title, message: described.body };
}

/** Why something cannot be used, in the interface language for the reasons the server
 * marks with a code (a platform engine the account may not use); the
 * server's own text otherwise. */
export function unavailableText(
  status: { unavailable_code?: string | null; unavailable_reason: string | null },
  messages: Messages,
): string {
  if (status.unavailable_code === "engine_not_allowed") {
    return messages.errors.engineNotAllowed;
  }
  return status.unavailable_reason ?? "";
}
