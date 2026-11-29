import { describe, expect, it } from "vitest";

import {
  chartScale,
  costFilterQuery,
  costFiltersFrom,
  costsCsvUrl,
  EMPTY_COST_FILTERS,
  fillDays,
} from "@/lib/costs";

const USER = "6f1c2b9e-7d3a-4b8e-9a0f-1c2d3e4f5a6b";

describe("cost filters", () => {
  it("leave out what is not set", () => {
    expect(costFilterQuery(EMPTY_COST_FILTERS)).toBe("");
    expect(
      costFilterQuery({ ...EMPTY_COST_FILTERS, provider: "runpod", dateFrom: "2026-11-01" }),
    ).toBe("?provider=runpod&date_from=2026-11-01");
  });

  it("use the API's parameter names in its order", () => {
    expect(
      costFilterQuery({
        provider: "gemini",
        kind: "image",
        userId: ` ${USER} `,
        dateFrom: "2026-11-01",
        dateTo: "2026-11-20",
      }),
    ).toBe(`?provider=gemini&kind=image&user_id=${USER}&date_from=2026-11-01&date_to=2026-11-20`);
  });

  it("give the CSV link the same filters", () => {
    expect(costsCsvUrl("/api/v1", EMPTY_COST_FILTERS)).toBe("/api/v1/admin/costs.csv");
    expect(costsCsvUrl("/api/v1", { ...EMPTY_COST_FILTERS, kind: "video", userId: USER })).toBe(
      `/api/v1/admin/costs.csv?kind=video&user_id=${USER}`,
    );
  });

  it("read back from a page address, dropping unknown kinds and malformed dates", () => {
    const filters = costFiltersFrom(
      new URLSearchParams(`provider=runpod&kind=nonsense&date_from=2026-11-01&date_to=tomorrow`),
    );
    expect(filters).toEqual({
      provider: "runpod",
      kind: "",
      userId: "",
      dateFrom: "2026-11-01",
      dateTo: "",
    });
    expect(costFilterQuery(costFiltersFrom(new URLSearchParams(`kind=tts&user_id=${USER}`)))).toBe(
      `?kind=tts&user_id=${USER}`,
    );
  });
});

describe("fillDays", () => {
  it("fills the days without a cost at $0, oldest first", () => {
    expect(
      fillDays([
        { day: "2026-11-03", cost_usd: "1.50" },
        { day: "2026-10-31", cost_usd: "0.25" },
      ]),
    ).toEqual([
      { day: "2026-10-31", costUsd: 0.25 },
      { day: "2026-11-01", costUsd: 0 },
      { day: "2026-11-02", costUsd: 0 },
      { day: "2026-11-03", costUsd: 1.5 },
    ]);
  });

  it("is empty without days and adds up a repeated day", () => {
    expect(fillDays([])).toEqual([]);
    expect(
      fillDays([
        { day: "2026-11-03", cost_usd: "1" },
        { day: "2026-11-03", cost_usd: "0.5" },
      ]),
    ).toEqual([{ day: "2026-11-03", costUsd: 1.5 }]);
  });
});

describe("chartScale", () => {
  it("rounds the top up to a readable amount with even ticks", () => {
    expect(chartScale(3.7)).toEqual({ max: 4, ticks: [0, 1, 2, 3, 4] });
    expect(chartScale(8.2)).toEqual({ max: 10, ticks: [0, 2.5, 5, 7.5, 10] });
    expect(chartScale(0.043)).toEqual({ max: 0.06, ticks: [0, 0.02, 0.04, 0.06] });
  });

  it("keeps the largest value inside the axis", () => {
    for (const value of [0.0007, 0.3, 1, 12.5, 99, 1234.5]) {
      const { max, ticks } = chartScale(value);
      expect(max).toBeGreaterThanOrEqual(value);
      expect(ticks[0]).toBe(0);
      expect(ticks[ticks.length - 1]).toBeCloseTo(max);
    }
  });

  it("has an axis even when nothing was spent", () => {
    expect(chartScale(0)).toEqual({ max: 1, ticks: [0, 1] });
  });
});
