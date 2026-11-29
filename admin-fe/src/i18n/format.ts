import type { Locale } from "@/i18n/locales";

/**
 * Dates, times, and lists in the interface language (as in the studio). Azerbaijani uses our
 * own month names and conjunction: browsers without full ICU data print "2026 M11 18" for `az`.
 */

const dateTimeFormats = new Map<Locale, Intl.DateTimeFormat>();
const dateFormats = new Map<Locale, Intl.DateTimeFormat>();
const dayFormats = new Map<Locale, Intl.DateTimeFormat>();
const listFormats = new Map<Locale, Intl.ListFormat>();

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
    () =>
      new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        timeStyle: "short",
      }),
  ).format(new Date(value));
}

/** "Oct 2, 2026" / "2 okt 2026": a day, in the interface language. */
export function formatDate(value: string, locale: Locale): string {
  if (locale === "az") return azDate(new Date(value));
  return cached(
    dateFormats,
    locale,
    () => new Intl.DateTimeFormat(locale, { dateStyle: "medium" }),
  ).format(new Date(value));
}

/** "Nov 18" / "18 noy": a "YYYY-MM-DD" day of the ledger (a UTC day), without its year. */
export function formatDay(day: string, locale: Locale): string {
  const date = new Date(`${day}T00:00:00Z`);
  if (locale === "az") return `${date.getUTCDate()} ${AZ_MONTHS_SHORT[date.getUTCMonth()]}`;
  return cached(
    dayFormats,
    locale,
    () =>
      new Intl.DateTimeFormat(locale, {
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      }),
  ).format(date);
}

/** "1:05": a length in minutes and seconds (a render's duration). */
export function formatDuration(milliseconds: number): string {
  const totalSeconds = Math.round(milliseconds / 1000);
  return `${Math.floor(totalSeconds / 60)}:${twoDigits(totalSeconds % 60)}`;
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
