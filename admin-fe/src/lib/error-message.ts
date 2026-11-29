import type { Messages } from "@/i18n/messages";
import { ApiError } from "@/lib/api-client";
import { describeError } from "@/lib/describe-error";

/** M41: the request got no answer at all (offline, or the backend is not there). */
export function isNetworkError(error: unknown): boolean {
  if (error instanceof ApiError) {
    return (!error.hasEnvelope && error.status >= 500) || [502, 504].includes(error.status);
  }
  return error instanceof TypeError;
}

/**
 * An API or network error as a translated title and a message, for an action that failed
 * (M41: the same vocabulary as the page and section error states, `describeError`).
 */
export function toReadableError(
  error: unknown,
  messages: Messages,
): { title: string; message: string } {
  const described = describeError(error, messages, {
    locale: messages.localeCode === "az" ? "az" : "en",
    isOnline: typeof navigator === "undefined" ? true : navigator.onLine,
    isDevelopment: process.env.NODE_ENV === "development",
  });
  return { title: described.title, message: described.body };
}
