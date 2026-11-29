"use client";

import { Badge } from "@/components/ui/badge";
import { Alert } from "@/components/ui/alert";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import type { AudioAssetRead, LineAudioAssetRead } from "@/lib/api-client";

/**
 * M33: what the checks of a speech take found (pitch against the other approved speech,
 * the transcript against the text), and what quality mode did with it. Shown while the take
 * waits for review; approving never depends on it.
 */
export function SpeechReviewNotes({
  audio,
}: {
  audio: AudioAssetRead | LineAudioAssetRead | null;
}) {
  const text = useMessages().speechReview;
  const review = audio?.review ?? null;
  if (audio === null || review === null || audio.status !== "pending_approval") {
    return null;
  }
  const problems: string[] = [];
  const pitch = review.pitch;
  if (pitch?.is_flagged && pitch.median_hz !== null && pitch.reference_hz !== null) {
    problems.push(
      text.pitch(
        Math.round(pitch.median_hz),
        Math.round(pitch.reference_hz),
        Math.round(pitch.difference_percent ?? 0),
      ),
    );
  }
  const speech = review.speech;
  if (speech?.is_flagged) {
    if (speech.is_cut_off) problems.push(text.cutOff);
    if (speech.skipped.length > 0) problems.push(text.skipped(speech.skipped.join(", ")));
    if (speech.misread.length > 0) {
      problems.push(
        text.misread(speech.misread.map((item) => `${item.expected} → ${item.heard}`).join(", ")),
      );
    }
    if (speech.extra.length > 0) problems.push(text.extra(speech.extra.join(", ")));
  }
  const isKept = !review.is_redo && review.take?.is_chosen === true;
  // M37: names the check heard differently are never counted; said, not flagged.
  const misheardNames = speech?.misheard_names ?? [];
  if (!review.is_redo && !isKept && problems.length === 0 && misheardNames.length === 0) {
    return null;
  }
  return (
    <div className="flex flex-col gap-2">
      {review.is_redo && (
        <p className="text-xs text-muted-strong">
          <Badge tone="info">{text.redone}</Badge> {text.redoneHint}
        </p>
      )}
      {isKept && (
        <p className="text-xs text-muted-strong">
          <Badge tone="info">{text.keptOriginal}</Badge> {text.keptOriginalHint}
        </p>
      )}
      {problems.length > 0 && (
        <Alert tone="warning" title={text.title}>
          <ul className="list-disc space-y-1 pl-4">
            {problems.map((problem) => (
              <li key={problem} className="break-words">
                {problem}
              </li>
            ))}
          </ul>
          {review.redo_skipped && (
            <p className="mt-1 text-xs">{text.redoSkipped[review.redo_skipped]}</p>
          )}
          <p className="mt-1 text-xs">{text.hint}</p>
        </Alert>
      )}
      {misheardNames.length > 0 && (
        <p className="text-xs text-muted">
          {text.misheardNames(
            misheardNames.map((item) => `${item.expected} → ${item.heard}`).join(", "),
          )}
        </p>
      )}
    </div>
  );
}

/** M36: whether a take waiting for review has something the checks flagged (the scene list
 * marks it). */
export function isSpeechFlagged(audio: AudioAssetRead | LineAudioAssetRead | null): boolean {
  const review = audio?.review ?? null;
  if (audio === null || review === null || audio.status !== "pending_approval") {
    return false;
  }
  return review.pitch?.is_flagged === true || review.speech?.is_flagged === true;
}

/** M36: the scene list's mark for a flagged take: "Listen before approving". */
export function SpeechFlag({ isFlagged }: { isFlagged: boolean }) {
  const text = useMessages().speechReview;
  if (!isFlagged) {
    return null;
  }
  return (
    <span title={text.title} className="inline-flex text-accent-strong">
      <Icon name="alert" className="size-3.5" />
      <span className="sr-only">{text.title}</span>
    </span>
  );
}
