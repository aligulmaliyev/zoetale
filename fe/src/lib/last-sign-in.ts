/**
 * M40: "Last used" on the sign-in card. After a successful Google sign-in the backend sets the
 * readable `last_sign_in` cookie (`__Host-last_sign_in` in production) to the URL-encoded
 * `method:email`; "Sign out" keeps it, "Sign out of all devices" clears it. It holds no secret.
 */
export const LAST_SIGN_IN_COOKIES = ["__Host-last_sign_in", "last_sign_in"] as const;

export interface LastSignIn {
  method: "google";
  email: string;
}

/** This browser's last sign-in from a `document.cookie` string, or null (none, or unknown). */
export function parseLastSignIn(cookieHeader: string): LastSignIn | null {
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator < 0) continue;
    const name = part.slice(0, separator).trim();
    if (!(LAST_SIGN_IN_COOKIES as readonly string[]).includes(name)) continue;
    let value: string;
    try {
      value = decodeURIComponent(part.slice(separator + 1).trim());
    } catch {
      return null;
    }
    const colon = value.indexOf(":");
    const method = value.slice(0, colon);
    const email = value.slice(colon + 1);
    if (colon < 0 || method !== "google" || !email.includes("@")) return null;
    return { method, email };
  }
  return null;
}
