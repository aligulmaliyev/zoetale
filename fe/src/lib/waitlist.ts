import type { Messages } from "@/i18n/messages";
import { ApiError } from "@/lib/api-client";

/** The fields of the request-access form people fill in (the honeypot is apart). */
export type AccessField = "name" | "email" | "wants" | "company";

export type AccessErrors = Partial<Record<AccessField, string>>;

export interface AccessValues {
  name: string;
  email: string;
  wants: string;
  company: string;
}

const FIELDS: readonly AccessField[] = ["name", "email", "wants", "company"];

/** The server's limits (`WaitlistCreate`), checked before sending. */
const MAX_LENGTH: Record<AccessField, number> = {
  name: 120,
  email: 254,
  wants: 1000,
  company: 120,
};

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** What is wrong with the form before it is sent: every field but the company is required. */
export function validateAccessRequest(values: AccessValues, messages: Messages): AccessErrors {
  const text = messages.landing.access.errors;
  const errors: AccessErrors = {};
  for (const field of FIELDS) {
    if (values[field].trim().length > MAX_LENGTH[field]) {
      errors[field] = text[field];
    }
  }
  if (values.name.trim() === "") {
    errors.name = text.name;
  }
  if (!EMAIL.test(values.email.trim())) {
    errors.email = text.email;
  }
  if (values.wants.trim() === "") {
    errors.wants = text.wants;
  }
  return errors;
}

/** The fields a 422 answer names (`details.errors[].loc`, e.g. `["body", "email"]`). */
export function accessErrorsFrom(error: unknown, messages: Messages): AccessErrors {
  const text = messages.landing.access.errors;
  const errors: AccessErrors = {};
  if (!(error instanceof ApiError) || error.status !== 422) {
    return errors;
  }
  const items = Array.isArray(error.details.errors) ? (error.details.errors as unknown[]) : [];
  for (const item of items) {
    const location = (item as { loc?: unknown }).loc;
    const field = Array.isArray(location) ? location[location.length - 1] : null;
    if (typeof field === "string" && (FIELDS as readonly string[]).includes(field)) {
      errors[field as AccessField] = text[field as AccessField];
    }
  }
  return errors;
}

/** The message under the form for an answer that is not about one field. */
export function accessProblem(error: unknown, messages: Messages): string {
  const text = messages.landing.access.errors;
  if (error instanceof ApiError && error.status === 429) {
    return text.rateLimited;
  }
  return text.generic;
}

/** M43: where the visitor came from, sent with the request (each value at most 200). */
export interface AccessSource {
  utm_source: string;
  utm_medium: string;
  utm_campaign: string;
  referrer: string;
}

const SOURCE_MAX_LENGTH = 200;

/** The landing page's `utm_*` parameters and the referrer of another site (never our own). */
export function accessSource(search: string, referrer: string, ownOrigin: string): AccessSource {
  const params = new URLSearchParams(search);
  const take = (value: string | null) => (value ?? "").trim().slice(0, SOURCE_MAX_LENGTH);
  let outside = "";
  try {
    if (referrer && new URL(referrer).origin !== ownOrigin) outside = referrer;
  } catch {
    outside = "";
  }
  return {
    utm_source: take(params.get("utm_source")),
    utm_medium: take(params.get("utm_medium")),
    utm_campaign: take(params.get("utm_campaign")),
    referrer: take(outside),
  };
}
