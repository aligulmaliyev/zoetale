export interface SubtitleCue {
  startMs: number;
  endMs: number;
  text: string;
}

const TIMING_PATTERN =
  /(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})/;

function toMs(hours: string, minutes: string, seconds: string, fraction: string): number {
  const milliseconds = Number(fraction.padEnd(3, "0"));
  return ((Number(hours) * 60 + Number(minutes)) * 60 + Number(seconds)) * 1000 + milliseconds;
}

/** Parses SRT text into cues; blocks without a timing line are skipped. */
export function parseSrt(text: string): SubtitleCue[] {
  const cues: SubtitleCue[] = [];
  for (const block of text.replace(/\r\n?/g, "\n").split(/\n\s*\n/)) {
    const lines = block.split("\n");
    const timingIndex = lines.findIndex((line) => TIMING_PATTERN.test(line));
    if (timingIndex === -1) {
      continue;
    }
    const match = TIMING_PATTERN.exec(lines[timingIndex]);
    const cueText = lines
      .slice(timingIndex + 1)
      .map((line) => line.trim())
      .filter((line) => line !== "")
      .join(" ");
    if (!match || cueText === "") {
      continue;
    }
    const [, h1, m1, s1, f1, h2, m2, s2, f2] = match;
    cues.push({ startMs: toMs(h1, m1, s1, f1), endMs: toMs(h2, m2, s2, f2), text: cueText });
  }
  return cues;
}

/** Index of the cue shown at `timeMs`, or -1 between cues. */
export function cueIndexAt(cues: SubtitleCue[], timeMs: number): number {
  return cues.findIndex((cue) => timeMs >= cue.startMs && timeMs < cue.endMs);
}
