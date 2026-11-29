"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n/locale-provider";
import { mediaUrl } from "@/lib/api-client";
import { PreviewSync, type PreviewPlan } from "@/lib/clip-preview";
import { formatDuration } from "@/lib/voiceover";

interface ClipPreviewPlayerProps {
  clipUrl: string;
  plan: PreviewPlan;
  /** Classes of the frame the video fills (the card's aspect ratio). */
  frameClassName: string;
  label: string;
}

/**
 * The clip (muted), its ambience when the scene keeps it, and the scene's voiceover played
 * together, cut, slowed, and mixed as the render will: one play / pause button and one
 * position slider drive them all.
 */
export function ClipPreviewPlayer({
  clipUrl,
  plan,
  frameClassName,
  label,
}: ClipPreviewPlayerProps) {
  const messages = useMessages();
  const sliderId = useId();
  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRefs = useRef<(HTMLAudioElement | null)[]>([]);
  const ambienceRef = useRef<HTMLAudioElement>(null);
  const syncRef = useRef<PreviewSync | null>(null);
  const frameRef = useRef<number | null>(null);
  const [positionMs, setPositionMs] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    const audio = audioRefs.current.slice(0, plan.audio.length);
    const ambience = plan.ambience ? ambienceRef.current : null;
    if (!video || audio.some((element) => element === null) || (plan.ambience && !ambience)) {
      return;
    }
    const sync = new PreviewSync(plan, video, audio as HTMLAudioElement[], ambience);
    syncRef.current = sync;
    const handleEnded = () => sync.handleClipEnded();
    video.addEventListener("ended", handleEnded);
    return () => {
      video.removeEventListener("ended", handleEnded);
      sync.pause();
      if (frameRef.current !== null) {
        cancelAnimationFrame(frameRef.current);
      }
      syncRef.current = null;
    };
  }, [plan, clipUrl]);

  function loop() {
    const sync = syncRef.current;
    if (!sync) {
      return;
    }
    sync.tick();
    setPositionMs(sync.positionMs);
    if (sync.isPlaying) {
      frameRef.current = requestAnimationFrame(loop);
    } else {
      frameRef.current = null;
      setIsPlaying(false);
    }
  }

  function handleToggle() {
    const sync = syncRef.current;
    if (!sync) {
      return;
    }
    if (sync.isPlaying) {
      sync.pause();
      setIsPlaying(false);
      return;
    }
    sync.play();
    setIsPlaying(true);
    setPositionMs(sync.positionMs);
    if (frameRef.current === null) {
      frameRef.current = requestAnimationFrame(loop);
    }
  }

  function handleSeek(value: number) {
    syncRef.current?.seek(value);
    setPositionMs(value);
  }

  const text = messages.clipPreview;
  return (
    <div className="flex flex-col gap-2">
      <div className={`${frameClassName} overflow-hidden rounded-control bg-media`}>
        <video
          ref={videoRef}
          src={mediaUrl(clipUrl)}
          muted
          playsInline
          preload="auto"
          aria-label={label}
          onClick={handleToggle}
          className="size-full object-cover"
        />
      </div>
      {plan.audio.map((segment, index) => (
        <audio
          key={`${segment.fileUrl}-${index}`}
          ref={(element) => {
            audioRefs.current[index] = element;
          }}
          src={mediaUrl(segment.fileUrl)}
          preload="auto"
          className="hidden"
        />
      ))}
      {plan.ambience && (
        <audio
          ref={ambienceRef}
          src={mediaUrl(plan.ambience.fileUrl)}
          preload="auto"
          className="hidden"
        />
      )}
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          onClick={handleToggle}
          aria-label={isPlaying ? text.pause : text.play}
          data-shortcut="play"
          className="shrink-0"
        >
          {isPlaying ? text.pause : text.play}
        </Button>
        <label htmlFor={sliderId} className="sr-only">
          {text.position}
        </label>
        <input
          id={sliderId}
          type="range"
          min={0}
          max={Math.round(plan.sceneMs)}
          step={10}
          value={Math.round(positionMs)}
          onChange={(event) => handleSeek(Number(event.target.value))}
          className="min-w-0 flex-1 accent-accent"
        />
        <span className="shrink-0 text-xs text-muted-strong tabular-nums">
          {formatDuration(positionMs)} / {formatDuration(plan.sceneMs)}
        </span>
      </div>
    </div>
  );
}
