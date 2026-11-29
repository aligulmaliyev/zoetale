import { queryString, type CostKind, type DailyCost } from "@/lib/api-client";

/** The cost ledger's filters, as the Costs page keeps them in its address. */
export interface CostFilters {
  provider: string;
  kind: CostKind | "";
  userId: string;
  dateFrom: string;
  dateTo: string;
}

export const EMPTY_COST_FILTERS: CostFilters = {
  provider: "",
  kind: "",
  userId: "",
  dateFrom: "",
  dateTo: "",
};

/** The providers the ledger records (`generation_costs.provider`). */
export const COST_PROVIDERS = ["gemini", "runpod", "elevenlabs"] as const;

export const COST_KINDS = [
  "text",
  "image",
  "tts",
  "video",
  "voice_design",
  "music",
  "ambience",
] as const satisfies readonly CostKind[];

// Every kind the API knows is listed above (a new one is a type error here).
const ALL_KINDS_LISTED: Exclude<CostKind, (typeof COST_KINDS)[number]> extends never
  ? true
  : false = true;
void ALL_KINDS_LISTED;

const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

function isCostKind(value: string): value is CostKind {
  return (COST_KINDS as readonly string[]).includes(value);
}

/** The filters in a page address (unknown or malformed values are dropped). */
export function costFiltersFrom(params: URLSearchParams): CostFilters {
  const kind = params.get("kind") ?? "";
  const dateFrom = params.get("date_from") ?? "";
  const dateTo = params.get("date_to") ?? "";
  return {
    provider: params.get("provider") ?? "",
    kind: isCostKind(kind) ? kind : "",
    userId: params.get("user_id") ?? "",
    dateFrom: DATE_PATTERN.test(dateFrom) ? dateFrom : "",
    dateTo: DATE_PATTERN.test(dateTo) ? dateTo : "",
  };
}

/** The API's query string for the filters (`?provider=…&date_from=…`), `""` with none. */
export function costFilterQuery(filters: CostFilters): string {
  return queryString({
    provider: filters.provider,
    kind: filters.kind,
    user_id: filters.userId.trim(),
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
  });
}

/** The CSV export of the same rows: a plain link the browser downloads with the session. */
export function costsCsvUrl(apiBaseUrl: string, filters: CostFilters): string {
  return `${apiBaseUrl}/admin/costs.csv${costFilterQuery(filters)}`;
}

function addDays(day: string, count: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

/** Every day from the first to the last with a cost, the days without one at $0, oldest
 * first, so the chart's bars stand for equal spans of time. */
export function fillDays(daily: readonly DailyCost[]): { day: string; costUsd: number }[] {
  if (daily.length === 0) {
    return [];
  }
  const byDay = new Map<string, number>();
  for (const entry of daily) {
    byDay.set(entry.day, (byDay.get(entry.day) ?? 0) + Number(entry.cost_usd));
  }
  const days = [...byDay.keys()].sort();
  const first = days[0];
  const last = days[days.length - 1];
  const filled: { day: string; costUsd: number }[] = [];
  for (let day = first; day <= last; day = addDays(day, 1)) {
    filled.push({ day, costUsd: byDay.get(day) ?? 0 });
  }
  return filled;
}

/**
 * A round top for a chart's value axis (1, 2, 2.5, or 5 times a power of ten, at least the
 * largest value) and its tick values from 0, so gridlines fall on readable amounts.
 */
export function chartScale(maxValue: number, tickCount = 4): { max: number; ticks: number[] } {
  if (!(maxValue > 0)) {
    return { max: 1, ticks: [0, 1] };
  }
  const roughStep = maxValue / tickCount;
  const power = 10 ** Math.floor(Math.log10(roughStep));
  const step = [1, 2, 2.5, 5, 10].map((factor) => factor * power).find((s) => s >= roughStep)!;
  const max = Math.ceil(maxValue / step - 1e-9) * step;
  const ticks: number[] = [];
  for (let index = 0; index * step <= max + step / 1e6; index += 1) {
    ticks.push(Number((index * step).toPrecision(12)));
  }
  return { max, ticks };
}
