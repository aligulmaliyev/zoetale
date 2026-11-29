"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import { DEFAULT_DENSITY, densityCookie, type Density } from "@/lib/density";

interface DensityContextValue {
  density: Density;
  setDensity: (density: Density) => void;
}

/** Without a provider (component tests) the studio is in its default density. */
const DensityContext = createContext<DensityContextValue>({
  density: DEFAULT_DENSITY,
  setDensity: () => {},
});

interface DensityProviderProps {
  /** The density the server rendered the page in (from the cookie). */
  initialDensity: Density;
  children: ReactNode;
}

export function DensityProvider({ initialDensity, children }: DensityProviderProps) {
  const [density, setDensityState] = useState(initialDensity);

  const setDensity = useCallback((next: Density) => {
    document.cookie = densityCookie(next);
    // The spacing tokens follow `data-density` at once; nothing on the server depends on it.
    document.documentElement.dataset.density = next;
    setDensityState(next);
  }, []);

  const value = useMemo(() => ({ density, setDensity }), [density, setDensity]);
  return <DensityContext.Provider value={value}>{children}</DensityContext.Provider>;
}

/** The density and how to change it. */
export function useDensity(): DensityContextValue {
  return useContext(DensityContext);
}
