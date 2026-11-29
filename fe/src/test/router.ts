import { vi } from "vitest";

/** The current path and query `usePathname` / `useSearchParams` return; tests may set them
 * (reset after each test). */
export const mockLocation = { pathname: "/", search: "" };

/** The `next/navigation` router every test gets (mocked in setup.ts); assert on `push`. */
export const mockRouter = {
  push: vi.fn(),
  replace: vi.fn(),
  back: vi.fn(),
  forward: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
};
