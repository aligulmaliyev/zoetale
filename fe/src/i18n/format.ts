import type { Locale } from "@/i18n/locales";

/**
 * Dates, times, and lists in the interface language. M36: Azerbaijani uses our own month
 * names and conjunction: browsers without full ICU data print "2026 M11 18" for `az`.
 */

const dateTimeFormats = new Map<Locale, Intl.DateTimeFormat>();
const dateFormats = new Map<Locale, Intl.DateTimeFormat>();
const listFormats = new Map<Locale, Intl.ListFormat>();
const timeFormats = new Map<Locale, Intl.DateTimeFormat>();
const monthFormats = new Map<Locale, Intl.DateTimeFormat>();
const monthYearFormats = new Map<Locale, Intl.DateTimeFormat>();

/** Azerbaijani month names, January first. */
export const AZ_MONTHS = [
  "yanvar",
  "fevral",
  "mart",
  "aprel",
  "may",
  "iyun",
  "iyul",
  "avqust",
  "sentyabr",
  "oktyabr",
  "noyabr",
  "dekabr",
] as const;

/** Short Azerbaijani month names (dates, charts, compact tables). */
export const AZ_MONTHS_SHORT = [
  "yan",
  "fev",
  "mar",
  "apr",
  "may",
  "iyn",
  "iyl",
  "avq",
  "sen",
  "okt",
  "noy",
  "dek",
] as const;

function cached<Format>(formats: Map<Locale, Format>, locale: Locale, create: () => Format) {
  let format = formats.get(locale);
  if (format === undefined) {
    format = create();
    formats.set(locale, format);
  }
  return format;
}

function twoDigits(value: number): string {
  return String(value).padStart(2, "0");
}

/** "18 noy 2026" in the viewer's time zone (a short month, like the English "Nov 18, 2026"). */
function azDate(date: Date): string {
  return `${date.getDate()} ${AZ_MONTHS_SHORT[date.getMonth()]} ${date.getFullYear()}`;
}

/** "15:05" in the viewer's time zone. */
function azTime(date: Date): string {
  return `${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`;
}

/** "Oct 2, 2026, 3:15 PM" / "2 okt 2026, 15:15": a moment, in the interface language. */
export function formatDateTime(value: string, locale: Locale): string {
  if (locale === "az") {
    const date = new Date(value);
    return `${azDate(date)}, ${azTime(date)}`;
  }
  return cached(
    dateTimeFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }),
  ).format(new Date(value));
}

/** "Oct 2, 2026" / "2 oktyabr 2026": a day, in the interface language. */
export function formatDate(value: string, locale: Locale): string {
  if (locale === "az") return azDate(new Date(value));
  return cached(
    dateFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { dateStyle: "medium" }),
  ).format(new Date(value));
}

/** "11:00 AM" / "11:00": a time of day in the viewer's time zone, in the interface language. */
export function formatTime(value: Date, locale: Locale): string {
  if (locale === "az") return azTime(value);
  return cached(
    timeFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { timeStyle: "short" }),
  ).format(value);
}

function monthIndex(month: string): number {
  return Number(month.slice(5, 7)) - 1;
}

/** "Oct" / "noy": the month of a "YYYY-MM" key (a calendar month in UTC). */
export function formatMonth(month: string, locale: Locale): string {
  if (locale === "az") return AZ_MONTHS_SHORT[monthIndex(month)] ?? month;
  return cached(
    monthFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }),
  ).format(new Date(`${month}-01T00:00:00Z`));
}

/** "October 2026" / "oktyabr 2026": a "YYYY-MM" key in full. */
export function formatMonthYear(month: string, locale: Locale): string {
  if (locale === "az") return `${AZ_MONTHS[monthIndex(month)] ?? month} ${month.slice(0, 4)}`;
  return cached(
    monthYearFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { month: "long", year: "numeric", timeZone: "UTC" }),
  ).format(new Date(`${month}-01T00:00:00Z`));
}

/** "Mira, Tom, and Ali" / "Mira, Tom və Ali". */
export function formatList(items: string[], locale: Locale): string {
  if (locale === "az") {
    if (items.length <= 1) return items.join("");
    return `${items.slice(0, -1).join(", ")} və ${items[items.length - 1]}`;
  }
  return cached(
    listFormats,
    locale,
    () => new Intl.ListFormat(locale, { style: "long", type: "conjunction" }),
  ).format(items);
}
