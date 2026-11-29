/** Google's daily request limits reset at midnight in this time zone (Gemini API rate limits). */
const QUOTA_TIME_ZONE = "America/Los_Angeles";

/** The backend's stable marker of an HTTP 402 from Gemini (`GEMINI_BILLING_MARKER`, M34). */
const BILLING_MARKER = "gemini_billing";

/**
 * Google refused the call because the key's prepaid balance is empty (HTTP 402, "prepayment
 * credits are depleted"). Nothing was generated or charged.
 */
export function isBillingDepleted(errorMessage: string | null | undefined): boolean {
  return (
    typeof errorMessage === "string" &&
    (errorMessage.includes(BILLING_MARKER) ||
      (/\b402\b/.test(errorMessage) && /prepay|credits|billing/i.test(errorMessage)))
  );
}

/**
 * Google refused the call because the user's key used up a limit (per minute, per day, or
 * spend): HTTP 429 RESOURCE_EXHAUSTED. Nothing was generated or charged.
 */
export function isQuotaExceeded(errorMessage: string | null | undefined): boolean {
  return (
    typeof errorMessage === "string" &&
    /\b429\b/.test(errorMessage) &&
    /RESOURCE_EXHAUSTED|exceeded your current quota/i.test(errorMessage)
  );
}

/**
 * Google's model was overloaded and gave up ("currently experiencing high demand", 503
 * UNAVAILABLE): temporary; the failed part produced nothing.
 */
export function isHighDemand(errorMessage: string | null | undefined): boolean {
  return (
    typeof errorMessage === "string" &&
    /high demand|overloaded|\b503\b|\bUNAVAILABLE\b/i.test(errorMessage)
  );
}

/**
 * Release 1.9: Gemini refused to draw the image ("Image generation blocked …", HTTP 400), or
 * answered with text only ("Gemini returned no image.", usually a safety block).
 */
export function isImageBlocked(errorMessage: string | null | undefined): boolean {
  return (
    typeof errorMessage === "string" && /generation blocked|returned no image/i.test(errorMessage)
  );
}

/**
 * M37: Gemini or the storage could not be reached after the retries (the backend's
 * "Network problem: could not reach Gemini", or a connection or timeout error).
 */
export function isNetworkProblem(errorMessage: string | null | undefined): boolean {
  return (
    typeof errorMessage === "string" &&
    /Network problem: could not reach|ConnectError|ConnectTimeout|ReadTimeout|TimeoutError|nodename nor servname|network error/i.test(
      errorMessage,
    )
  );
}

/** The next midnight Pacific time after `now`, when the daily limits reset. */
export function nextQuotaReset(now: Date): Date {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: QUOTA_TIME_ZONE,
      hourCycle: "h23",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    })
      .formatToParts(now)
      .map((part) => [part.type, Number(part.value)]),
  ) as Record<string, number>;
  const wallClock = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
  );
  // The Pacific wall clock minus UTC (negative), whole seconds.
  const offsetMs = wallClock - Math.floor(now.getTime() / 1000) * 1000;
  return new Date(Date.UTC(parts.year, parts.month - 1, parts.day + 1) - offsetMs);
}
