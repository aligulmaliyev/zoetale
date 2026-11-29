import { describe, expect, it } from "vitest";

import {
  formatKeyValueLines,
  formatPercent,
  formatToggles,
  inviteLink,
  isoToLocal,
  localToIso,
  parseKeyValueLines,
  parseList,
  parseToggles,
  parseValue,
} from "@/lib/ops";

describe("parseList", () => {
  it("splits on commas and lines, trims, and keeps each once", () => {
    expect(parseList(" a@x.com, b@x.com\n\na@x.com ,c ")).toEqual(["a@x.com", "b@x.com", "c"]);
    expect(parseList("  ")).toEqual([]);
  });
});

describe("parseValue", () => {
  it("reads empty, booleans, numbers, and text", () => {
    expect(parseValue("")).toBeNull();
    expect(parseValue("true")).toBe(true);
    expect(parseValue("false")).toBe(false);
    expect(parseValue("1500")).toBe(1500);
    expect(parseValue("-2.5")).toBe(-2.5);
    expect(parseValue("1080p")).toBe("1080p");
  });
});

describe("key=value lines", () => {
  it("round-trips and refuses a line without a key", () => {
    const values = parseKeyValueLines(
      "monthly_credits=2500\n\nend_card=false\nmax_render_resolution=1080p",
    );
    expect(values).toEqual({
      monthly_credits: 2500,
      end_card: false,
      max_render_resolution: "1080p",
    });
    expect(parseKeyValueLines(formatKeyValueLines(values!))).toEqual(values);
    expect(parseKeyValueLines("monthly_credits")).toBeNull();
    expect(parseKeyValueLines("=5")).toBeNull();
  });
});

describe("toggles", () => {
  it("reads name=on / name=off and refuses anything else", () => {
    expect(parseToggles("pro=on, free = OFF")).toEqual({ pro: true, free: false });
    expect(parseToggles("")).toEqual({});
    expect(parseToggles("pro=maybe")).toBeNull();
    expect(formatToggles({ pro: true, free: false })).toBe("pro=on, free=off");
  });
});

describe("formatting", () => {
  it("shows a share with one decimal", () => {
    expect(formatPercent(0)).toBe("0.0%");
    expect(formatPercent(0.125)).toBe("12.5%");
    expect(formatPercent(1)).toBe("100.0%");
  });

  it("turns datetime-local values into ISO times and back", () => {
    expect(localToIso("")).toBeNull();
    const iso = localToIso("2026-11-21T09:30");
    expect(iso).not.toBeNull();
    expect(isoToLocal(iso)).toBe("2026-11-21T09:30");
    expect(isoToLocal(null)).toBe("");
  });

  it("builds the studio's invite link", () => {
    expect(inviteLink("https://example.com/", "AB23 CD")).toBe(
      "https://example.com/sign-in?invite=AB23%20CD",
    );
  });
});
