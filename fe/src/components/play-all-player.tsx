"use client";

import { useEffect, useRef, useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useMessages } from "@/i18n/locale-provider";
import { mediaUrl, type SceneRead } from "@/lib/api-client";
import { formatDuration, playAllQueue, totalDurationMs, type PlayAllItem } from "@/lib/voiceover";

interface PlaybackSession {
  /** The queue as it was when "Play all" was pressed; polling does not reshuffle it. */
  items: PlayAllItem[];
  index: number;
}

interface PlayAllPlayerProps {
  scenes: SceneRead[];
  /** The scene being played, or null when stopped; the page highlights its row. */
  onPlayingSceneChange: (sceneId: string | null) => void;
  /** In a workspace's narrow scene-list column: stacked, smaller text. */
  isCompact?: boolean;
}

/** Plays every reviewable scene audio in order through one hidden `<audio>` element. */
export function PlayAllPlayer({
  scenes,
  onPlayingSceneChange,
  isCompact = false,
}: PlayAllPlayerProps) {
  const messages = useMessages();
  const audioRef = useRef<HTMLAudioElement>(null);
  const [session, setSession] = useState<PlaybackSession | null>(null);
  const [isPaused, setIsPaused] = useState(false);
  const [hasFinished, setHasFinished] = useState(false);

  const queue = playAllQueue(scenes);
  const current = session ? session.items[session.index] : null;
  const currentStatus = scenes.find((scene) => scene.id === current?.sceneId)?.current_audio
    ?.status;

  useEffect(() => {
    onPlayingSceneChange(current?.sceneId ?? null);
  }, [current?.sceneId, onPlayingSceneChange]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !current) {
      return;
    }
    audio.src = mediaUrl(current.fileUrl);
    // Blocked autoplay leaves the player paused; "Resume" starts it again.
    audio.play().catch(() => setIsPaused(true));
  }, [current]);

  useEffect(() => () => audioRef.current?.pause(), []);

  function start() {
    if (queue.length === 0) {
      return;
    }
    setHasFinished(false);
    setIsPaused(false);
    setSession({ items: queue, index: 0 });
  }

  function stop() {
    const audio = audioRef.current;
    if (audio) {
      audio.pause();
      audio.removeAttribute("src");
    }
    setIsPaused(false);
    setSession(null);
  }

  function next() {
    if (!session) {
      return;
    }
    if (session.index + 1 < session.items.length) {
      setIsPaused(false);
      setSession({ ...session, index: session.index + 1 });
    } else {
      stop();
      setHasFinished(true);
    }
  }

  function togglePause() {
    const audio = audioRef.current;
    if (!audio) {
      return;
    }
    if (isPaused) {
      setIsPaused(false);
      audio.play().catch(() => setIsPaused(true));
    } else {
      setIsPaused(true);
      audio.pause();
    }
  }

  const total = totalDurationMs(queue);

  return (
    <Card className={`flex flex-col gap-3 ${isCompact ? "p-3" : "p-4"}`}>
      <div
        className={`flex flex-col gap-1 ${isCompact ? "" : "sm:flex-row sm:items-start sm:gap-3"}`}
      >
        <div className="min-w-0 flex-1">
          <h3 className={`font-semibold ${isCompact ? "text-sm" : "text-base"}`}>
            {messages.playAll.title}
          </h3>
          <p className={`text-muted-strong ${isCompact ? "text-xs" : "text-sm"}`}>
            {messages.playAll.body}
          </p>
        </div>
        <p className="text-sm text-muted-strong tabular-nums">
          {messages.playAll.total(formatDuration(total))}
          <span aria-hidden="true"> · </span>
          {messages.playAll.trackCount(queue.length, scenes.length)}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {session === null ? (
          <Button variant="primary" onClick={start} disabled={queue.length === 0}>
            {messages.playAll.play}
          </Button>
        ) : (
          <>
            <Button variant="primary" onClick={togglePause}>
              {isPaused ? messages.playAll.resume : messages.playAll.pause}
            </Button>
            <Button onClick={next}>{messages.playAll.next}</Button>
            <Button variant="ghost" onClick={stop}>
              {messages.playAll.stop}
            </Button>
          </>
        )}
        <div role="status" className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
          {current && session && (
            <>
              <span className="font-medium">
                {messages.playAll.nowPlaying(
                  current.sceneNumber,
                  session.index + 1,
                  session.items.length,
                )}
              </span>
              {currentStatus && <StatusBadge status={currentStatus} />}
            </>
          )}
          {!current && hasFinished && (
            <span className="text-muted-strong">{messages.playAll.finished}</span>
          )}
          {!current && !hasFinished && queue.length === 0 && (
            <span className="text-muted-strong">{messages.playAll.empty}</span>
          )}
        </div>
      </div>

      <audio
        ref={audioRef}
        data-testid="play-all-audio"
        preload="auto"
        onEnded={next}
        onError={() => {
          if (session) {
            next();
          }
        }}
        onPlay={() => setIsPaused(false)}
        onPause={(event) => {
          if (!event.currentTarget.ended) {
            setIsPaused(true);
          }
        }}
        className="hidden"
      />
    </Card>
  );
}
