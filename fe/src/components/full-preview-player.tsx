"use client";

import { useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from "react";

import { CropMarks } from "@/components/media-frame";
import { ASPECT_LAYOUTS, toAspectRatio } from "@/components/scene-image-card";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Icon } from "@/components/ui/icon";
import { useAudioMix } from "@/hooks/use-animation";
import { useMessages } from "@/i18n/locale-provider";
import { mediaUrl, type ProjectRead } from "@/lib/api-client";
import { PreviewSync, ambienceMix } from "@/lib/clip-preview";
import {
  previewSequence,
  sequenceLengthMs,
  shotOffsets,
  type PreviewShot,
} from "@/lib/full-preview";
import { formatDuration } from "@/lib/voiceover";

export interface ShotControls {
  toggle: () => void;
}

/**
 * The whole video before it is rendered: every scene with a finished clip and approved audio,
 * one after another, cut, slowed, and mixed as the render will (scene by scene `PreviewSync`).
 * Nothing is rendered or paid for.
 */
export function FullPreviewPlayer({
  project,
  sceneId = null,
  onSceneChange,
  isBare = false,
}: {
  project: ProjectRead;
  /** A scene to show (the workspace's selection); the preview jumps there, playing on if it was. */
  sceneId?: string | null;
  /** Told the scene of the shot shown, also when the preview moves on by itself. */
  onSceneChange?: (sceneId: string) => void;
  /** In a workspace: no card, the viewer as large as the column allows. */
  isBare?: boolean;
}) {
  const messages = useMessages();
  const text = messages.fullPreview;
  const mix = useAudioMix();
  const mixKey = mix.data ? JSON.stringify(ambienceMix(mix.data)) : "";
  const projectKey = JSON.stringify(project.scenes);
  const sequence = useMemo(
    () => previewSequence(project, mixKey ? JSON.parse(mixKey) : null),
    // The scenes' media and statuses decide the sequence; a new object with the same content
    // keeps the players (and their position).
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectKey, mixKey, project.format, project.ambient_mode],
  );
  const { shots, skipped } = sequence;
  const offsets = useMemo(() => shotOffsets(shots), [shots]);
  const totalMs = sequenceLengthMs(shots);
  const [index, setIndex] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [positionMs, setPositionMs] = useState(0);
  const controlsRef = useRef<ShotControls>(null);
  const [jumpedTo, setJumpedTo] = useState(sceneId);
  if (sceneId !== jumpedTo) {
    setJumpedTo(sceneId);
    const target = shots.findIndex((item) => item.sceneId === sceneId);
    if (target !== -1 && target !== Math.min(index, shots.length - 1)) {
      setIndex(target);
      setPositionMs(0);
    }
  }
  const shownSceneId = shots[Math.min(index, shots.length - 1)]?.sceneId;
  const onSceneChangeRef = useRef(onSceneChange);
  useEffect(() => {
    onSceneChangeRef.current = onSceneChange;
  });
  useEffect(() => {
    if (shownSceneId) {
      onSceneChangeRef.current?.(shownSceneId);
    }
  }, [shownSceneId]);

  if (shots.length === 0) {
    return null;
  }

  const safeIndex = Math.min(index, shots.length - 1);
  const shot = shots[safeIndex];
  const aspectRatio = toAspectRatio(project.aspect_ratio);

  function goTo(next: number, keepPlaying: boolean) {
    setIndex(next);
    setPositionMs(0);
    setIsPlaying(keepPlaying);
  }

  return (
    <Card
      className={`flex flex-col gap-4 ${isBare ? "border-0 bg-transparent p-0 shadow-none" : "p-4 sm:p-5"}`}
    >
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3
            className={
              isBare ? "text-sm font-semibold" : "font-display text-lg font-semibold tracking-tight"
            }
          >
            {text.title}
          </h3>
          {!isBare && <p className="mt-1 max-w-2xl text-sm text-muted-strong">{text.intro}</p>}
        </div>
        <span className="timecode text-sm text-muted-strong">
          {formatDuration(offsets[safeIndex] + positionMs)} / {formatDuration(totalMs)}
        </span>
      </header>

      <div
        className={
          isBare
            ? `mx-auto ${aspectRatio === "9:16" ? "viewer-portrait" : "viewer-landscape"}`
            : "mx-auto w-full max-w-2xl"
        }
      >
        <div
          className={`relative ${isBare ? (aspectRatio === "9:16" ? "aspect-[9/16] w-full" : "aspect-video w-full") : ASPECT_LAYOUTS[aspectRatio].frameClassName} overflow-hidden rounded-control bg-media`}
        >
          <ShotStage
            key={`${shot.sceneId}-${shot.clipUrl}`}
            ref={controlsRef}
            shot={shot}
            label={text.sceneOf(shot.sceneNumber, project.scenes.length)}
            autoPlay={isPlaying}
            onPosition={setPositionMs}
            onPlayingChange={setIsPlaying}
            onEnded={() => {
              if (safeIndex < shots.length - 1) {
                goTo(safeIndex + 1, true);
              } else {
                setIsPlaying(false);
              }
            }}
          />
          <CropMarks />
          <span className="slate absolute top-3 left-4 rounded-[4px] bg-media/70 px-2 py-0.5 text-media-foreground">
            {text.sceneOf(shot.sceneNumber, project.scenes.length)}
          </span>
        </div>
      </div>

      <ol aria-label={text.timelineLabel} className="flex h-2.5 w-full gap-0.5">
        {shots.map((item, shotIndex) => {
          const fill =
            shotIndex < safeIndex
              ? 100
              : shotIndex === safeIndex
                ? Math.min(100, (positionMs / item.plan.sceneMs) * 100)
                : 0;
          return (
            <li
              key={item.sceneId}
              className="h-full"
              style={{ flexGrow: item.plan.sceneMs, flexBasis: 0 }}
            >
              <button
                type="button"
                aria-label={text.jumpTo(item.sceneNumber)}
                aria-current={shotIndex === safeIndex ? "step" : undefined}
                onClick={() => goTo(shotIndex, isPlaying)}
                className="relative block size-full overflow-hidden rounded-[2px] bg-border focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <span
                  className="absolute inset-y-0 left-0 bg-accent"
                  style={{ width: `${fill}%` }}
                />
              </button>
            </li>
          );
        })}
      </ol>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          aria-label={text.previous}
          disabled={safeIndex === 0}
          onClick={() => goTo(safeIndex - 1, isPlaying)}
        >
          <Icon name="chevronLeft" />
        </Button>
        <Button
          size="sm"
          variant="primary"
          aria-label={isPlaying ? messages.clipPreview.pause : messages.clipPreview.play}
          data-shortcut="play"
          onClick={() => controlsRef.current?.toggle()}
        >
          <Icon name={isPlaying ? "pause" : "play"} />
          {isPlaying ? messages.clipPreview.pause : messages.clipPreview.play}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-label={text.next}
          disabled={safeIndex === shots.length - 1}
          onClick={() => goTo(safeIndex + 1, isPlaying)}
        >
          <Icon name="chevronRight" />
        </Button>
        <p className="min-w-0 flex-1 truncate text-sm text-muted-strong">{shot.caption}</p>
      </div>

      {skipped.length > 0 && <p className="text-xs text-muted">{text.skipped(skipped.length)}</p>}
    </Card>
  );
}

interface ShotStageProps {
  ref: Ref<ShotControls>;
  shot: PreviewShot;
  label: string;
  /** Start playing as soon as the media is ready (the previous shot just ended). */
  autoPlay: boolean;
  onPosition: (positionMs: number) => void;
  onPlayingChange: (isPlaying: boolean) => void;
  onEnded: () => void;
}

/** One shot's clip, voice, and ambience on one sync; remounted for every shot (also the
 * timeline's player, `ProjectTimeline`). */
export function ShotStage({
  ref,
  shot,
  label,
  autoPlay,
  onPosition,
  onPlayingChange,
  onEnded,
}: ShotStageProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRefs = useRef<(HTMLAudioElement | null)[]>([]);
  const ambienceRef = useRef<HTMLAudioElement>(null);
  const syncRef = useRef<PreviewSync | null>(null);
  const frameRef = useRef<number | null>(null);
  const callbacks = useRef({ onPosition, onPlayingChange, onEnded });
  useEffect(() => {
    callbacks.current = { onPosition, onPlayingChange, onEnded };
  });

  function loop() {
    const sync = syncRef.current;
    if (!sync) {
      return;
    }
    sync.tick();
    callbacks.current.onPosition(sync.positionMs);
    if (sync.isPlaying) {
      frameRef.current = requestAnimationFrame(loop);
      return;
    }
    frameRef.current = null;
    if (sync.isEnded) {
      callbacks.current.onEnded();
    } else {
      callbacks.current.onPlayingChange(false);
    }
  }

  function start() {
    const sync = syncRef.current;
    if (!sync) {
      return;
    }
    sync.play();
    callbacks.current.onPlayingChange(true);
    if (frameRef.current === null) {
      frameRef.current = requestAnimationFrame(loop);
    }
  }

  useImperativeHandle(ref, () => ({
    toggle: () => {
      const sync = syncRef.current;
      if (sync?.isPlaying) {
        sync.pause();
        callbacks.current.onPlayingChange(false);
      } else {
        start();
      }
    },
  }));

  useEffect(() => {
    const video = videoRef.current;
    const audio = audioRefs.current.slice(0, shot.plan.audio.length);
    const ambience = shot.plan.ambience ? ambienceRef.current : null;
    if (!video || audio.some((element) => element === null) || (shot.plan.ambience && !ambience)) {
      return;
    }
    const sync = new PreviewSync(shot.plan, video, audio as HTMLAudioElement[], ambience);
    syncRef.current = sync;
    const handleEnded = () => sync.handleClipEnded();
    video.addEventListener("ended", handleEnded);
    if (autoPlay) {
      start();
    }
    return () => {
      video.removeEventListener("ended", handleEnded);
      sync.pause();
      if (frameRef.current !== null) {
        cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
      }
      syncRef.current = null;
    };
    // Mounted once per shot (the parent keys it); autoPlay is read only at mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shot]);

  return (
    <>
      <video
        ref={videoRef}
        src={mediaUrl(shot.clipUrl)}
        muted
        playsInline
        preload="auto"
        aria-label={label}
        className="size-full object-cover"
      />
      {shot.plan.audio.map((segment, index) => (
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
      {shot.plan.ambience && (
        <audio
          ref={ambienceRef}
          src={mediaUrl(shot.plan.ambience.fileUrl)}
          preload="auto"
          className="hidden"
        />
      )}
    </>
  );
}
