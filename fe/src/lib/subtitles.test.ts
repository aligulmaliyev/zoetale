import { describe, expect, it } from "vitest";

import { cueIndexAt, parseSrt } from "./subtitles";

const SRT = `1
00:00:00,100 --> 00:00:01,500
Lava flows

2
00:00:01,500 --> 00:00:03,250
down the
mountain.

`;

describe("parseSrt", () => {
  it("parses cues with their times and joins multi-line text", () => {
    expect(parseSrt(SRT)).toEqual([
      { startMs: 100, endMs: 1500, text: "Lava flows" },
      { startMs: 1500, endMs: 3250, text: "down the mountain." },
    ]);
  });

  it("accepts CRLF line endings, dots as the decimal mark, and hours", () => {
    const text = "1\r\n01:02:03.5 --> 01:02:04.25\r\nHello\r\n";
    expect(parseSrt(text)).toEqual([{ startMs: 3_723_500, endMs: 3_724_250, text: "Hello" }]);
  });

  it("skips blocks without a timing line or without text", () => {
    expect(parseSrt("garbage\n\n2\n00:00:01,000 --> 00:00:02,000\n\n")).toEqual([]);
    expect(parseSrt("")).toEqual([]);
  });
});

describe("cueIndexAt", () => {
  const cues = parseSrt(SRT);

  it("finds the cue shown at a time (start inclusive, end exclusive)", () => {
    expect(cueIndexAt(cues, 100)).toBe(0);
    expect(cueIndexAt(cues, 1499)).toBe(0);
    expect(cueIndexAt(cues, 1500)).toBe(1);
  });

  it("returns -1 before, between, or after cues", () => {
    expect(cueIndexAt(cues, 0)).toBe(-1);
    expect(cueIndexAt(cues, 3250)).toBe(-1);
  });
});
