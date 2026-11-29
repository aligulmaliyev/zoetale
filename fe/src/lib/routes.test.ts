import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

import { describe, expect, it } from "vitest";

import { isStudioPath, LEGACY_REDIRECTS, routes, STUDIO_PATTERNS, studioRelative } from "./routes";

const SRC = join(__dirname, "..");

/** API paths (`/projects/...` under `/api/v1`), not pages: the client and its types. */
const API_FILES = new Set(["lib/api-client.ts", "types/api.ts", "lib/routes.ts"]);

/** A string or template literal that starts with a studio section's old path. */
const OLD_PATH = /["'`]\/(projects|series|characters|locations|music|review|account|billing)\b/;

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) {
      return sourceFiles(path);
    }
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

describe("studio routes (M46)", () => {
  it("live under /app", () => {
    expect(routes.home).toBe("/app");
    expect(routes.project("p1").storyboard).toBe("/app/projects/p1/storyboard");
    expect(routes.project("p1").page("render")).toBe("/app/projects/p1/render");
    expect(routes.series("s1").character("c1")).toBe("/app/series/s1/characters/c1");
    expect(routes.series("s1").newEpisode).toBe("/app/series/s1/episodes/new");
    expect(routes.newProjectFrom("p 1")).toBe("/app/projects/new?from=p%201");
    expect(routes.billing).toBe("/app/billing");
    expect(routes.checkout("x")).toBe("/app/billing/checkout/x");
  });

  it("tell studio pages from public ones", () => {
    expect(isStudioPath("/app")).toBe(true);
    expect(isStudioPath("/app/series/s1")).toBe(true);
    expect(isStudioPath("/application")).toBe(false);
    expect(isStudioPath("/")).toBe(false);
    expect(isStudioPath("/pricing")).toBe(false);
    expect(studioRelative("/app")).toBe("/");
    expect(studioRelative("/app/review")).toBe("/review");
  });

  it("redirect every old address to its page under /app", () => {
    const sources = LEGACY_REDIRECTS.map((redirect) => redirect.source);
    for (const section of ["projects", "series", "characters", "locations", "music", "review"]) {
      expect(sources).toContain(`/${section}`);
      expect(sources).toContain(`/${section}/:path*`);
    }
    expect(LEGACY_REDIRECTS).toContainEqual({
      source: "/account/billing",
      destination: "/app/billing",
    });
    expect(sources.indexOf("/account/billing")).toBeLessThan(sources.indexOf("/account/:path*"));
    for (const redirect of LEGACY_REDIRECTS) {
      expect(redirect.destination.startsWith("/app/")).toBe(true);
    }
  });

  it("are matched with the /app prefix", () => {
    expect(STUDIO_PATTERNS.series.test("/app/series/0b5f0f3e-1111-4222-8333-444455556666")).toBe(
      true,
    );
    expect(STUDIO_PATTERNS.seriesMusic.test("/app/series/s1/music")).toBe(true);
    expect(STUDIO_PATTERNS.seriesMusic.test("/series/s1/music")).toBe(false);
  });

  it("are never written by hand outside lib/routes.ts", () => {
    const offenders = sourceFiles(SRC).flatMap((file) => {
      const name = relative(SRC, file);
      if (API_FILES.has(name)) {
        return [];
      }
      return readFileSync(file, "utf8")
        .split("\n")
        .map((line, index) => ({ line, index }))
        .filter(({ line }) => OLD_PATH.test(line) && !/^\s*(\*|\/\/)/.test(line))
        .map(({ line, index }) => `${name}:${index + 1}: ${line.trim()}`);
    });
    expect(offenders).toEqual([]);
  });
});
