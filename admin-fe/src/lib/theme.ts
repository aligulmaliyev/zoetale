/** The colour themes. The studio is dark-first: dark is the default, light is "daylight", and
 * "system" follows the operating system. */
export const THEMES = ["dark", "light", "system"] as const;

export type Theme = (typeof THEMES)[number];

export const DEFAULT_THEME: Theme = "dark";

/** The cookie that remembers the chosen theme (read on the server, so the first paint is
 * already in it and nothing flashes). */
export const THEME_COOKIE = "theme";

export const THEME_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24 * 365;

/** The stored value as a supported theme; anything else is the default. */
export function toTheme(value: string | null | undefined): Theme {
  return THEMES.find((theme) => theme === value) ?? DEFAULT_THEME;
}
