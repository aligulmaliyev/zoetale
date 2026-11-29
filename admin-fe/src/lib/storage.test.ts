import { describe, expect, it } from "vitest";

import {
  BYTES_PER_GB,
  bytesToGb,
  formatBytes,
  gbToBytes,
  parseGb,
  parseLimit,
  storagePercent,
} from "@/lib/storage";

describe("GB and bytes", () => {
  it("convert both ways with 1 GB = 1024³ bytes (the server's 10 GB default)", () => {
    expect(gbToBytes(10)).toBe(10 * 1024 ** 3);
    expect(bytesToGb(10 * 1024 ** 3)).toBe(10);
    expect(gbToBytes(2.5)).toBe(2_684_354_560);
    expect(bytesToGb(gbToBytes(2.5))).toBe(2.5);
    expect(gbToBytes(0)).toBe(0);
  });

  it("round a size to two decimals for the form", () => {
    expect(bytesToGb(BYTES_PER_GB / 3)).toBe(0.33);
  });

  it("read a typed size, with a comma or a point", () => {
    expect(parseGb("10")).toBe(10);
    expect(parseGb(" 2,5 ")).toBe(2.5);
    expect(parseGb("0")).toBe(0);
    expect(parseGb("-1")).toBeNull();
    expect(parseGb("ten")).toBeNull();
    expect(parseGb("")).toBeNull();
  });
});

describe("parseLimit", () => {
  it("accepts whole numbers in the range only", () => {
    expect(parseLimit("4", 1, 50)).toBe(4);
    expect(parseLimit("50", 1, 50)).toBe(50);
    expect(parseLimit("0", 1, 50)).toBeNull();
    expect(parseLimit("51", 1, 50)).toBeNull();
    expect(parseLimit("2.5", 1, 50)).toBeNull();
    expect(parseLimit("", 1, 50)).toBeNull();
  });
});

describe("formatBytes", () => {
  it("picks the largest unit that keeps the value at 1 or more", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(250 * 1024 ** 2)).toBe("250 MB");
    expect(formatBytes(10 * 1024 ** 3)).toBe("10 GB");
    expect(formatBytes(1.25 * 1024 ** 3)).toBe("1.25 GB");
    expect(formatBytes(12.34 * 1024 ** 3)).toBe("12.3 GB");
  });

  it("shows a dash for a size that was not counted", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(undefined)).toBe("—");
  });
});

describe("storagePercent", () => {
  it("is the share of the quota in whole percent, past 100 when over", () => {
    expect(storagePercent(gbToBytes(2.5), gbToBytes(10))).toBe(25);
    expect(storagePercent(gbToBytes(12), gbToBytes(10))).toBe(120);
    expect(storagePercent(0, gbToBytes(10))).toBe(0);
  });

  it("is unknown until counted, and full at once for a quota of 0", () => {
    expect(storagePercent(null, gbToBytes(10))).toBeNull();
    expect(storagePercent(1, 0)).toBe(100);
    expect(storagePercent(0, 0)).toBe(0);
  });
});
