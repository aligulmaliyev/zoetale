/** The column every public page sits in. */
export const PUBLIC_SECTION = "mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-10";

/**
 * The pages anyone may read without signing in, besides the landing: linked in its footer,
 * listed in the sitemap, and let through by the auth gate. `key` names the page's texts in
 * `messages.legal.pages`.
 */
export const PUBLIC_PAGES = [
  { href: "/terms", key: "terms" },
  { href: "/privacy", key: "privacy" },
  { href: "/refunds", key: "refunds" },
  { href: "/acceptable-use", key: "acceptableUse" },
  { href: "/contact", key: "contact" },
] as const;

export type PublicPageKey = (typeof PUBLIC_PAGES)[number]["key"];

/** Where "Request access" goes from any public page. */
export const REQUEST_ACCESS_HREF = "/#request-access";

/** M44: the pricing page, public like the legal pages (the auth gate and the sitemap). */
export const PRICING_HREF = "/pricing";
