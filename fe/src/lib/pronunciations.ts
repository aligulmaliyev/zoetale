import type { PronunciationEntry } from "@/lib/api-client";

/**
 * M36: the pronunciation list of a narration project or a series: words the voice says as
 * written in `say`. The server checks the same limits (422); the editor checks them first.
 */

export const MAX_PRONUNCIATIONS = 50;
export const MAX_WORD_LENGTH = 60;
export const MAX_SAY_LENGTH = 120;

export type PronunciationProblem =
  | { kind: "empty"; index: number }
  | { kind: "tooLong"; index: number }
  | { kind: "duplicate"; index: number; word: string }
  | { kind: "tooMany" };

/** The entries as they are saved: both texts trimmed. */
export function cleanPronunciations(entries: readonly PronunciationEntry[]): PronunciationEntry[] {
  return entries.map((entry) => ({ word: entry.word.trim(), say: entry.say.trim() }));
}

/** The first thing the server would refuse in the list, or null. */
export function pronunciationProblem(
  entries: readonly PronunciationEntry[],
): PronunciationProblem | null {
  if (entries.length > MAX_PRONUNCIATIONS) {
    return { kind: "tooMany" };
  }
  const seen = new Set<string>();
  const cleaned = cleanPronunciations(entries);
  for (const [index, entry] of cleaned.entries()) {
    if (entry.word === "" || entry.say === "") {
      return { kind: "empty", index };
    }
    if (entry.word.length > MAX_WORD_LENGTH || entry.say.length > MAX_SAY_LENGTH) {
      return { kind: "tooLong", index };
    }
    const key = entry.word.toLocaleLowerCase();
    if (seen.has(key)) {
      return { kind: "duplicate", index, word: entry.word };
    }
    seen.add(key);
  }
  return null;
}

/** Whether two lists save the same thing (after trimming, in order). */
export function isSamePronunciations(
  left: readonly PronunciationEntry[],
  right: readonly PronunciationEntry[],
): boolean {
  const a = cleanPronunciations(left);
  const b = cleanPronunciations(right);
  return (
    a.length === b.length &&
    a.every((entry, index) => entry.word === b[index]?.word && entry.say === b[index]?.say)
  );
}
