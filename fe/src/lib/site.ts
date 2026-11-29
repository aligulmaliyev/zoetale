/**
 * Where the public site lives (absolute URLs for metadata, the sitemap, and robots.txt):
 * `NEXT_PUBLIC_SITE_URL`, `http://localhost:3000` in development.
 */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000").replace(
  /\/+$/,
  "",
);

/** M48: the release this build is (`NEXT_PUBLIC_APP_VERSION`, `x.y` from release/x.y). */
export const APP_VERSION = (process.env.NEXT_PUBLIC_APP_VERSION ?? "").trim() || "dev";

/** The social preview image (`public/brand/zoetale-og-image.png`, from plans/brand/): the logo on the ground. */
export const OG_IMAGE = { url: "/brand/zoetale-og-image.png", width: 1200, height: 630 } as const;

/** The admin panel (its own app and origin): `NEXT_PUBLIC_ADMIN_URL`; empty hides its links. */
export const ADMIN_URL = (process.env.NEXT_PUBLIC_ADMIN_URL ?? "").trim().replace(/\/+$/, "");

/** Where an admin opens the admin panel; null for everyone else and when no URL is set. */
export function adminPanelUrl(role: string, url: string = ADMIN_URL): string | null {
  return role === "admin" && url !== "" ? url : null;
}

/**
 * M44: a public page's URL in one language: English is the bare path, Azerbaijani adds
 * `?lang=az` (`proxy.ts` turns it into the `locale` cookie).
 */
export function localizedPath(path: string, locale: string): string {
  return locale === "en" ? path : `${path}?lang=${locale}`;
}

/** M44: a public page's canonical URL and its hreflang alternates (relative to `SITE_URL`). */
export function languageAlternates(path: string, locale: string) {
  return {
    canonical: localizedPath(path, locale),
    languages: {
      en: localizedPath(path, "en"),
      az: localizedPath(path, "az"),
      "x-default": path,
    },
  };
}
