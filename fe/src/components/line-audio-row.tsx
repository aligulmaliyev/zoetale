"use client";

import { useState } from "react";

import { PricedLabel } from "@/components/credits";
import { CharacterAvatar } from "@/components/character-avatar";
import { LimitHint } from "@/components/limit-hint";
import { RegenerateReasonField } from "@/components/regenerate-reason-field";
import { ReuseVersionButton } from "@/components/reuse-version-button";
import { SpeechReviewNotes } from "@/components/speech-review-notes";
import { StatusBadge } from "@/components/status-badge";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useMessages } from "@/i18n/locale-provider";
import {
  mediaUrl,
  type CharacterRead,
  type DialogueLineRead,
  type RegenerateReasonBody,
} from "@/lib/api-client";
import { formatDuration } from "@/lib/voiceover";

interface LineAudioRowProps {
  /** The episode the line belongs to (its caches are refreshed after a reuse). */
  projectId: string;
  line: DialogueLineRead;
  lineNumber: number;
  speaker: CharacterRead | null;
  isLocked: boolean;
  isPlaying: boolean;
  isApproving: boolean;
  isRegenerating: boolean;
  error: unknown;
  onApprove: () => void;
  /** M33: with the reason the user picked (optional; kept on the job only). */
  onRegenerate: (reason?: RegenerateReasonBody) => void;
  /** M36: what a new take costs (0 or missing: no price shown). */
  priceUsd?: number | null;
}

/** One dialogue line on the Voiceover page: who speaks, what, its audio, and its actions. */
export function LineAudioRow({
  projectId,
  line,
  lineNumber,
  speaker,
  isLocked,
  isPlaying,
  isApproving,
  isRegenerating,
  error,
  onApprove,
  onRegenerate,
  priceUsd = null,
}: LineAudioRowProps) {
  const messages = useMessages();
  const audio = line.current_audio;
  const status = audio?.status ?? null;
  const name = speaker?.name ?? messages.character.narrator;
  const [reason, setReason] = useState<RegenerateReasonBody | null>(null);
  const canRegenerate = audio !== null && status !== "generating";

  return (
    <div
      className={`flex flex-col gap-2 rounded-control p-2 transition-colors sm:flex-row sm:items-start sm:gap-3 ${
        isPlaying ? "bg-surface-subtle ring-1 ring-focus" : ""
      }`}
    >
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <CharacterAvatar character={speaker} size="sm" />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            <span className="font-semibold">{name}</span>
            {line.style && <span className="text-xs italic">{line.style}</span>}
            {status && <StatusBadge status={status} />}
            {isPlaying && (
              <span className="text-xs font-medium text-foreground">
                {messages.audio.nowPlaying}
              </span>
            )}
          </p>
          <p className="text-sm break-words text-muted-strong">{line.text}</p>
          {status === "generating" && (
            <p role="status" className="flex items-center gap-2 text-xs text-muted">
              <Spinner className="size-3" />
              {messages.lineAudio.generating}
            </p>
          )}
          {status === "failed" && (
            <div role="alert" className="flex flex-col gap-1 text-xs text-danger-strong">
              <p>{messages.lineAudio.failed(audio?.error_message ?? null)}</p>
              <LimitHint errorMessage={audio?.error_message} />
            </div>
          )}
          {status === "draft" && audio?.file_url && (
            <p className="text-xs text-accent-strong">{messages.lineAudio.staleHint}</p>
          )}
          <SpeechReviewNotes audio={audio} />
          {audio?.file_url && status !== "generating" && (
            <div className="flex max-w-sm items-center gap-2">
              <audio
                controls
                preload="none"
                src={mediaUrl(audio.file_url)}
                aria-label={messages.lineAudio.player(name, lineNumber)}
                className="h-9 min-w-0 flex-1"
              />
              {audio.duration_ms !== null && (
                <span className="text-xs tabular-nums">{formatDuration(audio.duration_ms)}</span>
              )}
            </div>
          )}
          {!audio && <p className="text-xs text-muted">{messages.lineAudio.empty}</p>}
          {error !== null && error !== undefined && <ErrorAlert error={error} />}
          {canRegenerate && status !== "failed" && (
            <RegenerateReasonField
              kind="speech"
              value={reason}
              onChange={setReason}
              isDisabled={isLocked || isRegenerating}
            />
          )}
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap justify-end gap-2 sm:pt-0.5">
        {status === "draft" && audio?.file_url && !isLocked && (
          <ReuseVersionButton
            projectId={projectId}
            target={{ kind: "line_audio", lineId: line.id }}
            isDisabled={isRegenerating}
          />
        )}
        {canRegenerate && (
          <Button
            size="sm"
            onClick={() => {
              onRegenerate(reason ?? undefined);
              setReason(null);
            }}
            isLoading={isRegenerating}
            disabled={isLocked}
          >
            {isRegenerating ? (
              messages.common.starting
            ) : (
              <PricedLabel label={messages.lineAudio.regenerate} usd={priceUsd} />
            )}
          </Button>
        )}
        {status === "pending_approval" && (
          <Button
            size="sm"
            variant="accent"
            onClick={onApprove}
            data-shortcut="approve"
            isLoading={isApproving}
            disabled={isLocked}
          >
            {isApproving ? messages.lineAudio.approving : messages.lineAudio.approve}
          </Button>
        )}
      </div>
    </div>
  );
}
