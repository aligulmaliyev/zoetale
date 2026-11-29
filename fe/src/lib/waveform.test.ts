import { describe, expect, it } from "vitest";

import { playedFraction, waveformPeaks } from "@/lib/waveform";

describe("waveformPeaks", () => {
  it("takes the peak of each slice, scaled to the loudest", () => {
    expect(waveformPeaks([0.1, -0.5, 0.25, 0.25], 2)).toEqual([1, 0.5]);
  });

  it("keeps silence at zero", () => {
    expect(waveformPeaks([0, 0, 0], 3)).toEqual([0, 0, 0]);
    expect(waveformPeaks([], 4)).toEqual([0, 0, 0, 0]);
  });

  it("gives more bars than samples without gaps", () => {
    expect(waveformPeaks([0.5, 1], 4)).toEqual([0.5, 0.5, 1, 1]);
  });

  it("asks for no bars", () => {
    expect(waveformPeaks([1], 0)).toEqual([]);
  });
});

describe("playedFraction", () => {
  it("is the share of the duration played, clamped", () => {
    expect(playedFraction(2, 8)).toBe(0.25);
    expect(playedFraction(9, 8)).toBe(1);
    expect(playedFraction(1, 0)).toBe(0);
    expect(playedFraction(1, Number.NaN)).toBe(0);
  });
});
