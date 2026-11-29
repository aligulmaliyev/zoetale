import { describe, expect, it } from "vitest";

import { formatDate, formatDay, formatDuration, formatList } from "@/i18n/format";
import { DEFAULT_LOCALE, LOCALE_NAMES, LOCALES, toLocale } from "@/i18n/locales";
import { getMessages } from "@/i18n/messages";
import { az } from "@/i18n/messages/az";
import { en } from "@/i18n/messages/en";

describe("toLocale", () => {
  it("keeps a supported language and falls back to English for anything else", () => {
    expect(toLocale("az")).toBe("az");
    expect(toLocale("en")).toBe("en");
    expect(toLocale("ru")).toBe(DEFAULT_LOCALE);
    expect(toLocale("")).toBe(DEFAULT_LOCALE);
    expect(toLocale(undefined)).toBe(DEFAULT_LOCALE);
    expect(toLocale(null)).toBe(DEFAULT_LOCALE);
  });

  it("names every language and has a catalogue for it", () => {
    for (const locale of LOCALES) {
      expect(LOCALE_NAMES[locale]).not.toBe("");
      expect(getMessages(locale).app.name).toBe("Zoetale");
    }
  });
});

/**
 * Every text of a catalogue, by its path. A function is called twice, with numbers and with
 * nulls, so both branches of "reason ?? fallback" and of a plural are seen.
 */
function leaves(node: unknown, path: string, out: Map<string, string>): Map<string, string> {
  if (typeof node === "string") {
    out.set(path, node);
  } else if (typeof node === "function") {
    const call = node as (...values: unknown[]) => unknown;
    const withNumbers = call(...Array.from({ length: node.length }, () => 2));
    const withNulls = call(...Array.from({ length: node.length }, () => null));
    out.set(path, `${String(withNumbers)} | ${String(withNulls)}`);
  } else if (node !== null && typeof node === "object") {
    for (const [key, value] of Object.entries(node)) {
      leaves(value, path === "" ? key : `${path}.${key}`, out);
    }
  }
  return out;
}

/** Texts that are the same in both languages on purpose: names, units, symbols, links. */
const SAME_IN_BOTH = [
  // The product's name and the panel's ("Admin" is the word in both languages).
  /^app\.(name|title|adminLabel)$/,
  /^auth\.devOnlyLabel$/,
  // Engine and company names.
  /^providers\.(runpod|gemini|elevenlabs)$/,
  // "Admin" as a role and as the actor of an audit entry.
  /^roles\.admin$/,
  /^audit\.actor$/,
  // "Video", "Render", "Format", "Model": the same words in both languages.
  /^costKinds\.video$/,
  /^stages\.render$/,
  /^project\.render$/,
  /^costs\.(format|model)$/,
  /^project\.format$/,
  // A dash for "none", and "day: amount" (both already in the interface language).
  /^jobs\.noProject$/,
  /^project\.missing$/,
  /^chart\.tooltip$/,
  // M43: engine and sign-in company names, the search key, a "start – end" range.
  /^ops\.engineNames\.(gemini|elevenlabs|runpod)$/,
  /^ops\.profile\.methods\.google$/,
  /^ops\.search\.shortcut$/,
  /^ops\.subscriptions\.periodRange$/,
  // M47: a gift's "start – end" window.
  /^ops\.gifts\.between$/,
  // M51: the studio's own words in each language, shown in a notification's preview.
  /^ops\.notifications\.studioWords\./,
  // "Status" and "Plan": the same words in both languages.
  /^ops\.(status|plan)$/,
  /^ops\.profile\.plan$/,
  /^ops\.usersFilter\.(status|plan_column)$/,
  // The tag the server writes when a user is flagged (data, not a text).
  /^ops\.content\.flaggedTag$/,
];

describe("the Azerbaijani catalogue", () => {
  const english = leaves(en, "", new Map());
  const azerbaijani = leaves(az, "", new Map());

  it("has exactly the texts of the English one", () => {
    expect([...azerbaijani.keys()].sort()).toEqual([...english.keys()].sort());
  });

  it("leaves no text empty", () => {
    const empty = [...azerbaijani].filter(([, text]) => text.trim() === "").map(([path]) => path);
    expect(empty).toEqual([]);
  });

  it("translates every text that is not a name, a unit, or a link", () => {
    const untranslated = [...azerbaijani]
      .filter(([path, text]) => english.get(path) === text)
      .map(([path]) => path)
      .filter((path) => !SAME_IN_BOTH.some((pattern) => pattern.test(path)));
    expect(untranslated).toEqual([]);
  });

  it("keeps the allowlist honest: every entry matches a text that is the same", () => {
    const same = [...azerbaijani]
      .filter(([path, text]) => english.get(path) === text)
      .map(([path]) => path);
    const unused = SAME_IN_BOTH.filter((pattern) => !same.some((path) => pattern.test(path)));
    expect(unused).toEqual([]);
  });

  it("never attaches a suffix to a variable", () => {
    expect(az.access.removeLabel("mira@example.com")).toBe("Girişi sil: mira@example.com");
    expect(az.common.pageRange(1, 50, 120)).toBe("1–50 / 120");
  });
});

describe("formatting follows the interface language", () => {
  it("joins names with the language's own conjunction", () => {
    expect(formatList(["Mira", "Tom"], "en")).toBe("Mira and Tom");
    expect(formatList(["Mira", "Tom"], "az")).toBe("Mira və Tom");
  });

  it("writes dates with the language's month names", () => {
    expect(formatDate("2026-10-02T12:00:00Z", "en")).toBe("Oct 2, 2026");
    expect(formatDate("2026-10-02T12:00:00Z", "az")).toBe("2 okt 2026");
  });

  it("writes a ledger day (UTC) without its year", () => {
    expect(formatDay("2026-11-18", "en")).toBe("Nov 18");
    expect(formatDay("2026-11-18", "az")).toBe("18 noy");
  });

  it("writes a length in minutes and seconds", () => {
    expect(formatDuration(65_400)).toBe("1:05");
    expect(formatDuration(0)).toBe("0:00");
  });
});
