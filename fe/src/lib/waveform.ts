/**
 * M36: the bars of a speech file's waveform, drawn by the browser from the decoded samples
 * (no server work, no library). Pure, so it is tested without audio.
 */

/** Bars a waveform has by default (enough for a 3–8 s line at the player's width). */
export const WAVEFORM_BARS = 96;

/**
 * Peak level of each of `bars` equal slices of `samples`, scaled so the loudest bar is 1
 * (silence stays 0). A slice shorter than one sample repeats its nearest sample.
 */
export function waveformPeaks(samples: ArrayLike<number>, bars: number = WAVEFORM_BARS): number[] {
  if (bars <= 0) {
    return [];
  }
  const peaks = new Array<number>(bars).fill(0);
  const length = samples.length;
  if (length === 0) {
    return peaks;
  }
  for (let bar = 0; bar < bars; bar += 1) {
    const start = Math.floor((bar * length) / bars);
    const end = Math.max(start + 1, Math.floor(((bar + 1) * length) / bars));
    let peak = 0;
    for (let index = start; index < end && index < length; index += 1) {
      const value = Math.abs(samples[index] ?? 0);
      if (value > peak) {
        peak = value;
      }
    }
    peaks[bar] = peak;
  }
  const loudest = Math.max(...peaks);
  return loudest > 0 ? peaks.map((peak) => peak / loudest) : peaks;
}

/** The part of a file played so far, 0–1, from the time and the duration (both in seconds). */
export function playedFraction(currentSeconds: number, durationSeconds: number): number {
  if (!Number.isFinite(durationSeconds) || durationSeconds <= 0) {
    return 0;
  }
  return Math.min(Math.max(currentSeconds / durationSeconds, 0), 1);
}
