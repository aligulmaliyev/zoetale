import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatDateTime,
  formatList,
  formatMonth,
  formatMonthYear,
  formatTime,
} from "@/i18n/format";

describe("Azerbaijani dates use our own month names", () => {
  // A local afternoon, so no time zone moves the day.
  const moment = new Date(2026, 10, 18, 15, 5).toISOString();

  it("formats a day", () => {
    expect(formatDate(moment, "az")).toBe("18 noy 2026");
  });

  it("formats a moment", () => {
    expect(formatDateTime(moment, "az")).toBe("18 noy 2026, 15:05");
  });

  it("formats a time of day in 24 hours", () => {
    expect(formatTime(new Date(2026, 0, 1, 9, 7), "az")).toBe("09:07");
  });

  it("formats month keys", () => {
    expect(formatMonth("2026-08", "az")).toBe("avq");
    expect(formatMonthYear("2026-01", "az")).toBe("yanvar 2026");
  });

  it("joins a list with və", () => {
    expect(formatList(["Mira", "Tom", "Ali"], "az")).toBe("Mira, Tom və Ali");
    expect(formatList(["Mira"], "az")).toBe("Mira");
  });

  it("keeps English on Intl", () => {
    expect(formatMonthYear("2026-10", "en")).toBe("October 2026");
  });
});
