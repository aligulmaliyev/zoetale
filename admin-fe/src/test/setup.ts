import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { mockLocation, mockRouter } from "@/test/router";

vi.mock("next/navigation", () => ({
  useRouter: () => mockRouter,
  useSelectedLayoutSegment: () => null,
  usePathname: () => mockLocation.pathname,
  useSearchParams: () => new URLSearchParams(mockLocation.search),
}));

afterEach(() => {
  cleanup();
  for (const method of Object.values(mockRouter)) {
    method.mockClear();
  }
  mockLocation.pathname = "/";
  mockLocation.search = "";
});
