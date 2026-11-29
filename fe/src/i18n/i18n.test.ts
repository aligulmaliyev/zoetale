import { describe, expect, it } from "vitest";

import { formatDate, formatList } from "@/i18n/format";
import { DEFAULT_LOCALE, LOCALE_NAMES, LOCALES, toLocale } from "@/i18n/locales";
import { getMessages } from "@/i18n/messages";
import { az, ordinal } from "@/i18n/messages/az";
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

describe("ordinal (Azerbaijani)", () => {
  it("picks the suffix from the last spoken word of the number", () => {
    expect([1, 2, 3, 4, 5, 6, 7, 8, 9].map(ordinal)).toEqual([
      "1-ci",
      "2-ci",
      "3-cü",
      "4-cü",
      "5-ci",
      "6-cı",
      "7-ci",
      "8-ci",
      "9-cu",
    ]);
    expect([10, 20, 30, 40, 50, 60, 70, 80, 90].map(ordinal)).toEqual([
      "10-cu",
      "20-ci",
      "30-cu",
      "40-cı",
      "50-ci",
      "60-cı",
      "70-ci",
      "80-ci",
      "90-cı",
    ]);
    expect([11, 13, 16, 19, 100, 106, 1000].map(ordinal)).toEqual([
      "11-ci",
      "13-cü",
      "16-cı",
      "19-cu",
      "100-cü",
      "106-cı",
      "1000-ci",
    ]);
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
  // M43: provider names in the paused-engine banner.
  /^platform\.engineNames\.(gemini|elevenlabs|runpod)$/,
  // Style names that are the same word in both languages.
  /^stylePresets\.presets\.(render3d|anime)$/,
  // "AI video": the product term in both languages.
  /^clipSource\.ai$/,
  // Engine and model names.
  /^videoSettings\.engines\.runpod_wan$/,
  /^videoSettings\.resolutionSizes\./,
  // "AI video": the product term in both languages.
  /^animation\.settingsLabel$/,
  /^clipSource\.providers\.(gemini|runpod_wan|runpod_talking_head|camera)$/,
  // "Shorts": the platform's name for vertical videos.
  /^shorts\.(title|playerLabel)$/,
  // "Thumbnail": the word creators use in both languages.
  /^publish\.thumbnail$/,
  /^app\.(name|siteName)$/,
  // Keyboard shortcuts.
  /^shell\.searchShortcut(Mac|Other)$/,
  // "Series · E3": the series' own title and the episode number.
  /^home\.episodeOf$/,
  // "S3" (a scene number) and "Video" (the same word in both languages).
  /^workspace\.(sceneTitle|lanes\.video)$/,
  // "Video": the same word in both languages, on the stage bar's play button.
  /^stageBar\.playVideo$/,
  // The Render stage's name and "Shorts" (the platform's word) as workspace tabs.
  /^workspace\.tabs\.(render|shorts)$/,
  // "12 scenes · 340 words": both counts are already in the interface language.
  /^workspace\.scriptSummary$/,
  // "Month: amount": the month name is already in the interface language.
  /^accountSpend\.monthValue$/,
  /^auth\.appName$/,
  // M44: the stage's name, social networks' names, and formats of a number.
  /^landing\.stages\.render$/,
  /^landing\.footer\.(networks\.|socialName$)/,
  /^landing\.pricing\.compare\.(none|gigabytes)$/,
  /^legal\.contactEmail$/,
  /^account\.onboarding\.steps\.\d\.href$/,
  /^stage\.render$/,
  /^render\.heading$/,
  /^render\.progressPercent$/,
  /^ttsProvider\.names\.(gemini|elevenlabs)$/,
  /^animation\.settings$/,
  /^clip\.plan$/,
  /^clipVersions\.details$/,
  /^spending\.kinds\.(video|voice_design)$/,
  /^videoSettings\.(tiers|resolutions)\./,
  /^videoSettings\.(price|priceLoading)$/,
  /^series\.languageAndRatio$/,
  /^music\.playing$/,
  /^export\.zipReady$/,
  /^castPicker\.position$/,
  /^episode\.backToSeries$/,
  /^invalidations\.voiceReplaced$/,
  /^invalidations\.itemType\.audio$/,
  // Formats only: a name or view with its size or version, translated where they come from.
  /^deletion\.item$/,
  /^cleanup\.labels\.design$/,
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

  it("keeps a number's noun singular and its ordinal suffix right", () => {
    expect(az.projectList.sceneCount(5)).toBe("5 səhnə");
    expect(az.scene.heading(3)).toBe("3-cü səhnə");
    expect(az.scene.moveUp(6)).toBe("6-cı səhnəni yuxarı daşı");
    expect(az.timeline.selectScene(3)).toBe("3-cü səhnəni seç");
    expect(az.timeline.selectScene(6)).toBe("6-cı səhnəni seç");
    expect(az.scriptAssistant.reviewScene(3)).toBe("3-cü səhnəni yoxla");
    expect(az.scriptAssistant.reviewScene(6)).toBe("6-cı səhnəni yoxla");
    expect(az.approval.summary(7, 9)).toBe("Təsdiqlənib: 7 / 9");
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
});
