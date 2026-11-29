import { describe, expect, it } from "vitest";

import { az } from "@/i18n/messages/az";
import { en } from "@/i18n/messages/en";
import type { TtsProviderRead } from "@/lib/api-client";

import {
  choosableProviders,
  isTtsAvailable,
  matchesVoiceSearch,
  readableVoiceTags,
  toggleAudioTag,
  ttsUnavailableReason,
  voiceDisplayName,
} from "./tts-providers";

const available: TtsProviderRead = {
  name: "gemini",
  is_available: true,
  unavailable_reason: null,
  is_default: true,
  is_platform: false,
};
const unavailable: TtsProviderRead = {
  ...available,
  is_available: false,
  unavailable_reason: "GEMINI_API_KEY is not set.",
};

describe("Gemini TTS availability", () => {
  it("is known only once the providers are loaded", () => {
    expect(isTtsAvailable([available])).toBe(true);
    expect(isTtsAvailable([unavailable])).toBe(false);
    expect(isTtsAvailable(undefined)).toBe(false);
  });

  it("explains why it is unavailable", () => {
    expect(ttsUnavailableReason([unavailable], en)).toBe(
      "Gemini TTS is unavailable: GEMINI_API_KEY is not set.",
    );
    expect(ttsUnavailableReason([available], en)).toBeNull();
    expect(ttsUnavailableReason(undefined, en)).toBeNull();
  });
});

describe("choosing a provider (M28)", () => {
  const elevenlabs: TtsProviderRead = {
    name: "elevenlabs",
    is_available: false,
    unavailable_reason: "Not open to your account.",
    is_default: false,
    is_platform: true,
  };

  it("offers the available providers and the current one", () => {
    expect(choosableProviders([available, elevenlabs], "gemini")).toEqual(["gemini"]);
    expect(choosableProviders([available, elevenlabs], "elevenlabs")).toEqual([
      "gemini",
      "elevenlabs",
    ]);
    expect(
      choosableProviders([available, { ...elevenlabs, is_available: true }], "gemini"),
    ).toEqual(["gemini", "elevenlabs"]);
    expect(choosableProviders(undefined, "gemini")).toEqual([]);
  });

  it("keeps at most two audio tags", () => {
    expect(toggleAudioTag([], "whispers")).toEqual(["whispers"]);
    expect(toggleAudioTag(["whispers", "laughs"], "sighs")).toEqual(["whispers", "laughs"]);
    expect(toggleAudioTag(["whispers", "laughs"], "whispers")).toEqual(["laughs"]);
  });
});

describe("a voice's name in the interface", () => {
  const voices = [{ short_name: "IKne3meq5aSn9XLyUdCD", friendly_name: "Charlie" }];

  it("is a Gemini voice's ID and an ElevenLabs voice's name", () => {
    expect(voiceDisplayName("Kore", "gemini", voices)).toBe("Kore");
    expect(voiceDisplayName("IKne3meq5aSn9XLyUdCD", "elevenlabs", voices)).toBe("Charlie");
  });

  it("falls back to the ID for a voice the list lacks or before it loads", () => {
    expect(voiceDisplayName("TestVoiceAyla0000001", "elevenlabs", voices)).toBe(
      "TestVoiceAyla0000001",
    );
    expect(voiceDisplayName("IKne3meq5aSn9XLyUdCD", "elevenlabs", undefined)).toBe(
      "IKne3meq5aSn9XLyUdCD",
    );
  });
});

describe("readableVoiceTags", () => {
  it("keeps at most three readable labels, dropping empty ones", () => {
    expect(
      readableVoiceTags("middle_aged, standard, calm, narrative_story; A calm voice.", en),
    ).toEqual(["Middle aged", "Calm", "Narration"]);
  });

  it("writes out labels the catalogue does not know", () => {
    expect(readableVoiceTags("gravelly_low", en)).toEqual(["Gravelly low"]);
  });

  it("gives nothing for a voice without labels", () => {
    expect(readableVoiceTags("", en)).toEqual([]);
    expect(readableVoiceTags("; Only a free description.", en)).toEqual([]);
  });

  it("uses the interface language for known labels", () => {
    expect(readableVoiceTags("young, warm", az)).toEqual([
      az.voiceGallery.tags.young,
      az.voiceGallery.tags.warm,
    ]);
  });
});

describe("matchesVoiceSearch", () => {
  it("finds a voice by any of its texts, ignoring case", () => {
    expect(matchesVoiceSearch(["Rachel", "Calm"], "cAL")).toBe(true);
    expect(matchesVoiceSearch(["Rachel"], "  ")).toBe(true);
    expect(matchesVoiceSearch(["Rachel"], "adam")).toBe(false);
  });
});
