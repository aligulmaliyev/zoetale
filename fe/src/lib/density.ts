/** How tightly the studio packs its controls and lists. Compact is the default: rows of
 * 32–40 px and 28 px controls, like an editing suite; comfortable gives everything more air. */
export const DENSITIES = ["compact", "comfortable"] as const;

export type Density = (typeof DENSITIES)[number];

export const DEFAULT_DENSITY: Density = "compact";

/** The cookie that remembers the chosen density (read on the server, like the theme, so the
 * first paint already has it). */
export const DENSITY_COOKIE = "density";

export const DENSITY_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 365;

/** The stored value as a supported density; anything else is the default. */
export function toDensity(value: string | null | undefined): Density {
  return DENSITIES.find((density) => density === value) ?? DEFAULT_DENSITY;
}

/** The `Set-Cookie`-style string the browser stores for a chosen density. */
export function densityCookie(density: Density): string {
  return `${DENSITY_COOKIE}=${density}; path=/; max-age=${DENSITY_COOKIE_MAX_AGE_SECONDS}; samesite=lax`;
}
