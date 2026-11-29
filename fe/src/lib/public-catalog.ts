import type {
  AuthConfigRead,
  CatalogRead,
  GiftAvailableRead,
  GiftOfferRead,
} from "@/lib/api-client";

/** How long the server keeps a catalog before reading it again (seconds). */
const REVALIDATE_SECONDS = 300;
const TIMEOUT_MS = 3000;

/**
 * M44: the plans and credit packs for the landing and `/pricing`, read on the server from
 * `GET /public/catalog` (no sign-in), so the prices are in the HTML. Null when the API cannot
 * be reached: the pricing section then says so instead of inventing a number.
 */
export async function fetchPublicCatalog(): Promise<CatalogRead | null> {
  const target = process.env.API_PROXY_TARGET ?? "http://localhost:8000";
  try {
    const response = await fetch(`${target}/api/v1/public/catalog`, {
      next: { revalidate: REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (!response.ok) {
      return null;
    }
    return (await response.json()) as CatalogRead;
  } catch {
    return null;
  }
}

/** M47: what the public site needs to know about sign-up (no sign-in, cached for a minute). */
export interface PublicSignUp {
  /** Anyone may make an account (`open_signups`); false when it cannot be read. */
  isSignupOpen: boolean;
  /** The launch gift the landing's band shows, or null. */
  gift: GiftOfferRead | null;
}

const SIGN_UP_REVALIDATE_SECONDS = 60;

async function readJson<T>(path: string): Promise<T | null> {
  const target = process.env.API_PROXY_TARGET ?? "http://localhost:8000";
  try {
    const response = await fetch(`${target}/api/v1${path}`, {
      next: { revalidate: SIGN_UP_REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    return response.ok ? ((await response.json()) as T) : null;
  } catch {
    return null;
  }
}

/** M47: `GET /auth/config` and `GET /public/gift`, read on the server for the public pages. */
export async function fetchPublicSignUp(): Promise<PublicSignUp> {
  const [config, gift] = await Promise.all([
    readJson<AuthConfigRead>("/auth/config"),
    readJson<GiftAvailableRead>("/public/gift"),
  ]);
  const isSignupOpen = config?.is_signup_open ?? false;
  return { isSignupOpen, gift: isSignupOpen ? (gift?.gift ?? null) : null };
}
