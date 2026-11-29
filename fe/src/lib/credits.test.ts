import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  AMOUNT_SENTINEL,
  creditsToUsd,
  formatCredits,
  splitAroundAmount,
  toCredits,
  videoMinutes,
} from "@/lib/credits";

describe("credits", () => {
  it("rounds dollars up to whole credits like the server", () => {
    expect(toCredits(0)).toBe(0);
    expect(toCredits(-1)).toBe(0);
    expect(toCredits(0.004)).toBe(1);
    expect(toCredits(0.0041)).toBe(2);
    expect(toCredits(0.039)).toBe(10);
    expect(toCredits(0.12)).toBe(30);
    expect(toCredits(1, 0.01)).toBe(100);
  });

  it("turns credits back into dollars", () => {
    expect(creditsToUsd(1250)).toBe(5);
    expect(creditsToUsd(1)).toBe(0.004);
  });

  it("groups thousands in the interface language", () => {
    expect(formatCredits(38, "en")).toBe("38");
    expect(formatCredits(1240, "en")).toBe("1,240");
    expect(formatCredits(1240, "az")).toBe("1.240");
    expect(formatCredits(1234567, "en")).toBe("1,234,567");
    expect(formatCredits(-3500, "az")).toBe("-3.500");
  });

  it("estimates video minutes", () => {
    expect(videoMinutes(1200, 500)).toBe(2);
    expect(videoMinutes(0, 500)).toBe(0);
    expect(videoMinutes(100, 0)).toBe(0);
  });

  it("splits a sentence around its amount", () => {
    expect(splitAroundAmount(`Generate all · ${AMOUNT_SENTINEL}`)).toEqual(["Generate all · ", ""]);
    expect(splitAroundAmount("No amount")).toBeNull();
  });
});

function sources(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) {
      return sources(path);
    }
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

describe("H3: the studio shows credits, never dollars", () => {
  it("no component or page formats dollars", () => {
    const root = join(__dirname, "..");
    const offenders = [...sources(join(root, "components")), ...sources(join(root, "app"))].filter(
      (path) => /\bformat(Usd|PricePerSecond)\b/.test(readFileSync(path, "utf8")),
    );
    expect(offenders).toEqual([]);
  });
});
