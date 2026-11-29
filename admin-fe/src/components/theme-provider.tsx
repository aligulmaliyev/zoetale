"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import { DEFAULT_THEME, THEME_COOKIE, THEME_COOKIE_MAX_AGE_SECONDS, type Theme } from "@/lib/theme";

interface ThemeContextValue {
  theme: Theme;
  setTheme: (theme: Theme) => void;
}

/** Without a provider (component tests) the studio is in its default theme. */
const ThemeContext = createContext<ThemeContextValue>({
  theme: DEFAULT_THEME,
  setTheme: () => {},
});

interface ThemeProviderProps {
  /** The theme the server rendered the page in (from the cookie). */
  initialTheme: Theme;
  children: ReactNode;
}

export function ThemeProvider({ initialTheme, children }: ThemeProviderProps) {
  const [theme, setThemeState] = useState(initialTheme);

  const setTheme = useCallback((next: Theme) => {
    document.cookie = `${THEME_COOKIE}=${next}; path=/; max-age=${THEME_COOKIE_MAX_AGE_SECONDS}; samesite=lax`;
    // The tokens follow `data-theme` at once; nothing on the server depends on it.
    document.documentElement.dataset.theme = next;
    setThemeState(next);
  }, []);

  const value = useMemo(() => ({ theme, setTheme }), [theme, setTheme]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

/** The colour theme and how to change it. */
export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
