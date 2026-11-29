"use client";

import { useEffect, useRef, useState } from "react";

import { CharacterAvatar } from "@/components/character-avatar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useMessages } from "@/i18n/locale-provider";
import { mediaUrl, type CharacterRead, type SceneRead } from "@/lib/api-client";
import {
  allLines,
  dialoguePlayQueue,
  playQueueDurationMs,
  speakerOf,
  type DialoguePlayItem,
} from "@/lib/dialogue";
import { formatDuration } from "@/lib/voiceover";

interface PlaybackSession {
  /** The queue as it was when "Play all" was pressed; polling does not reshuffle it. */
  items: DialoguePlayItem[];
  index: number;
}

interface DialoguePlayAllProps {
  scenes: SceneRead[];
  cast: CharacterRead[];
  /** The line being played, or null when stopped; the page highlights its row. */
  onPlayingLineChange: (lineId: string | null) => void;
  /** In a workspace's narrow scene-list column: stacked, smaller text. */
  isCompact?: boolean;
}

/**
 * Plays every reviewable line in order through one hidden `<audio>`, with the silence the
 * render puts between lines (longer when the speaker changes) and between scenes.
 */
export function DialoguePlayAll({
  scenes,
  cast,
  onPlayingLineChange,
  isCompact = false,
}: DialoguePlayAllProps) {
  const messages = useMessages();
  const audioRef = useRef<HTMLAudioElement>(null);
  const gapTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [session, setSession] = useState<PlaybackSession | null>(null);
  const [isPaused, setIsPaused] = useState(false);
  const [hasFinished, setHasFinished] = useState(false);

  const queue = dialoguePlayQueue(scenes);
  const lineCount = allLines(scenes).length;
  const current = session ? session.items[session.index] : null;

  useEffect(() => {
    onPlayingLineChange(current?.lineId ?? null);
  }, [current?.lineId, onPlayingLineChange]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !current) {
      return;
    }
    audio.src = mediaUrl(current.fileUrl);
    audio.play().catch(() => setIsPaused(true));
  }, [current]);

  useEffect(
    () => () => {
      audioRef.current?.pause();
      if (gapTimer.current) {
        clearTimeout(gapTimer.current);
      }
    },
    [],
  );

  function clearGap() {
    if (gapTimer.current) {
      clearTimeout(gapTimer.current);
      gapTimer.current = null;
    }
  }

  function stop() {
    clearGap();
    const audio = audioRef.current;
    if (audio) {
      audio.pause();
      audio.removeAttribute("src");
    }
    setIsPaused(false);
    setSession(null);
  }

  function advance(from: PlaybackSession) {
    if (from.index + 1 < from.items.length) {
      setIsPaused(false);
      setSession({ ...from, index: from.index + 1 });
    } else {
      stop();
      setHasFinished(true);
    }
  }

  function handleEnded() {
    if (!session || !current) {
      return;
    }
    clearGap();
    const from = session;
    gapTimer.current = setTimeout(() => advance(from), current.gapAfterMs);
  }

  function togglePause() {
    const audio = audioRef.current;
    if (!audio) {
      return;
    }
    if (isPaused) {
      setIsPaused(false);
      if (audio.ended && session) {
        advance(session);
      } else {
        audio.play().catch(() => setIsPaused(true));
      }
    } else {
      setIsPaused(true);
      clearGap();
      audio.pause();
    }
  }

  const speaker = current ? speakerOf({ character_id: current.characterId }, cast) : null;

  return (
    <Card className={`flex flex-col gap-3 ${isCompact ? "p-3" : "p-4"}`}>
      <div
        className={`flex flex-col gap-1 ${isCompact ? "" : "sm:flex-row sm:items-start sm:gap-3"}`}
      >
        <div className="min-w-0 flex-1">
          <h3 className={`font-semibold ${isCompact ? "text-sm" : "text-base"}`}>
            {messages.dialoguePlayAll.title}
          </h3>
          <p className={`text-muted-strong ${isCompact ? "text-xs" : "text-sm"}`}>
            {messages.dialoguePlayAll.body}
          </p>
        </div>
        <p className="text-sm text-muted-strong tabular-nums">
          {messages.playAll.total(formatDuration(playQueueDurationMs(queue)))}
          <span aria-hidden="true"> · </span>
          {messages.dialoguePlayAll.trackCount(queue.length, lineCount)}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {session === null ? (
          <Button
            variant="primary"
            onClick={() => {
              setHasFinished(false);
              setIsPaused(false);
              setSession({ items: queue, index: 0 });
            }}
            disabled={queue.length === 0}
          >
            {messages.playAll.play}
          </Button>
        ) : (
          <>
            <Button variant="primary" onClick={togglePause}>
              {isPaused ? messages.playAll.resume : messages.playAll.pause}
            </Button>
            <Button
              onClick={() => {
                clearGap();
                advance(session);
              }}
            >
              {messages.dialoguePlayAll.next}
            </Button>
            <Button variant="ghost" onClick={stop}>
              {messages.playAll.stop}
            </Button>
          </>
        )}
        <div role="status" className="flex min-w-0 items-center gap-2 text-sm">
          {current && (
            <>
              <CharacterAvatar character={speaker} size="xs" />
              <span className="truncate font-medium">
                {messages.dialoguePlayAll.nowPlaying(
                  speaker?.name ?? messages.character.narrator,
                  current.sceneNumber,
                )}
              </span>
            </>
          )}
          {!current && hasFinished && (
            <span className="text-muted-strong">{messages.dialoguePlayAll.finished}</span>
          )}
          {!current && !hasFinished && queue.length === 0 && (
            <span className="text-muted-strong">{messages.playAll.empty}</span>
          )}
        </div>
      </div>
      <audio
        ref={audioRef}
        data-testid="dialogue-play-all-audio"
        preload="auto"
        onEnded={handleEnded}
        onError={() => {
          if (session) {
            advance(session);
          }
        }}
        onPlay={() => setIsPaused(false)}
        className="hidden"
      />
    </Card>
  );
}
