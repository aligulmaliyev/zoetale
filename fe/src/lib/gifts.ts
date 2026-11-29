import type { CatalogRead } from "@/lib/api-client";
import { isDraftCatalog } from "@/lib/pricing";

/**
 * M47: the gift pop-up's "Later" and the `?gift=` link, pure. "Later" keeps the gift id and
 * a short hash of the session's CSRF token: every sign-in makes a new token, so the offer
 * comes back at the next sign-in without the server keeping anything.
 */

export const GIFT_LATER_KEY = "gift_later";

/** FNV-1a, 32 bits, as 8 hex digits: enough to tell one session's token from another's. */
export function shortHash(value: string): string {
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

/** What "Later" stores for a gift in this session. */
export function laterValue(giftId: string, csrfToken: string | null): string {
  return `${giftId}:${shortHash(csrfToken ?? "")}`;
}

/** Whether the stored "Later" still holds back this gift in this session. */
export function isPostponed(
  stored: string | null,
  giftId: string,
  csrfToken: string | null,
): boolean {
  return stored !== null && stored === laterValue(giftId, csrfToken);
}

/** A gift code from the page's `?gift=` (trimmed, upper-case), or null. */
export function giftCodeFrom(search: URLSearchParams | null): string | null {
  const code = search?.get("gift")?.trim().toUpperCase().slice(0, 32);
  return code ? code : null;
}

/**
 * Whether credits can be bought now: the catalog sells through Paddle and is published. The
 * fake provider and a draft catalog sell nothing, so the studio offers a gift code instead.
 */
export function canBuyCredits(catalog: CatalogRead | undefined | null): boolean {
  return Boolean(catalog && catalog.provider === "paddle" && !isDraftCatalog(catalog));
}
