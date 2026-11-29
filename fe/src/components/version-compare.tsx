"use client";

import { useEffect, useId, useRef, useState, type RefObject } from "react";

import { MediaDialog } from "@/components/media-dialog";
import { ASPECT_LAYOUTS, type AspectRatio } from "@/components/scene-image-card";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { useMessages } from "@/i18n/locale-provider";
import { mediaUrl } from "@/lib/api-client";

/** Clips drifting further apart than this are pulled back together. */
const SYNC_TOLERANCE_SECONDS = 0.12;

/** The large view keeps each side in the clip's own shape: a wide frame fills its column, a
 * tall one is as high as the screen allows. */
const LARGE_FRAMES: Record<AspectRatio, string> = {
  "16:9": "aspect-video w-full",
  "9:16": "mx-auto aspect-[9/16] h-[min(68vh,40rem)] max-w-full",
};

export interface CompareSide {
  id: string;
  version: number;
  fileUrl: string;
  caption: string;
  alt: string;
  canRestore: boolean;
}

/** The versions to compare: the two picked, or the one picked beside the current one. */
export function comparisonPair<T extends { id: string; is_current: boolean }>(
  versions: readonly T[],
  pickedIds: readonly string[],
): [T, T] | null {
  const picked = pickedIds
    .map((id) => versions.find((version) => version.id === id))
    .filter((version): version is T => version !== undefined);
  if (picked.length >= 2) {
    return [picked[0], picked[1]];
  }
  const current = versions.find((version) => version.is_current);
  if (picked.length === 1 && current && picked[0].id !== current.id) {
    return [current, picked[0]];
  }
  return null;
}

/** Picks or unpicks a version; a third pick replaces the oldest one. */
export function togglePick(pickedIds: readonly string[], id: string): string[] {
  if (pickedIds.includes(id)) {
    return pickedIds.filter((item) => item !== id);
  }
  return [...pickedIds, id].slice(-2);
}

interface VersionComparisonProps {
  title: string;
  kind: "image" | "clip";
  aspectRatio: AspectRatio;
  sides: [CompareSide, CompareSide];
  restoringId: string | null;
  isRestoreDisabled: boolean;
  onRestore: (id: string) => void;
}

/**
 * Two versions side by side, each with "Restore this one" when it can become current again;
 * clips play together from one control. "Open large" shows the same in a dialog.
 */
export function VersionComparison(props: VersionComparisonProps) {
  const messages = useMessages();
  const headingId = useId();
  const [isLarge, setIsLarge] = useState(false);
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <h3 id={headingId} className="text-sm font-semibold">
          {props.title}
        </h3>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setIsLarge(true)}>
          <Icon name="eye" />
          {messages.versionCompare.openLarge}
        </Button>
      </div>
      {/* One set of media at a time, so the clips never play twice. */}
      {isLarge ? (
        <MediaDialog title={props.title} onClose={() => setIsLarge(false)}>
          <ComparisonBody {...props} isLarge />
        </MediaDialog>
      ) : (
        <ComparisonBody {...props} isLarge={false} />
      )}
    </section>
  );
}

function ComparisonBody({
  kind,
  aspectRatio,
  sides,
  restoringId,
  isRestoreDisabled,
  onRestore,
  isLarge,
}: VersionComparisonProps & { isLarge: boolean }) {
  const messages = useMessages();
  const leftRef = useRef<HTMLVideoElement>(null);
  const rightRef = useRef<HTMLVideoElement>(null);
  const frame = isLarge
    ? LARGE_FRAMES[aspectRatio]
    : `${ASPECT_LAYOUTS[aspectRatio].frameClassName} w-full`;
  return (
    <div className="flex flex-col gap-2">
      <div className={`grid grid-cols-2 ${isLarge ? "gap-4" : "gap-2"}`}>
        {sides.map((side, index) => (
          <figure key={side.id} className="flex min-w-0 flex-col gap-2">
            <figcaption
              className={`truncate font-medium ${isLarge ? "text-sm text-media-foreground" : "text-xs text-muted-strong"}`}
            >
              {side.caption}
            </figcaption>
            <div className={`${frame} overflow-hidden rounded-control bg-media`}>
              {kind === "image" ? (
                <MediaImage
                  fileUrl={side.fileUrl}
                  alt={side.alt}
                  sizes={isLarge ? "50vw" : "(min-width: 640px) 240px, 50vw"}
                  className="size-full object-contain"
                />
              ) : (
                <video
                  ref={index === 0 ? leftRef : rightRef}
                  src={mediaUrl(side.fileUrl)}
                  aria-label={side.alt}
                  muted
                  playsInline
                  preload="metadata"
                  className="size-full object-contain"
                />
              )}
            </div>
            {side.canRestore && (
              <Button
                size="sm"
                className="self-start"
                onClick={() => onRestore(side.id)}
                isLoading={restoringId === side.id}
                disabled={isRestoreDisabled || restoringId !== null}
                aria-label={messages.versionCompare.restoreThisLabel(side.version)}
              >
                {messages.versionCompare.restoreThis}
              </Button>
            )}
          </figure>
        ))}
      </div>
      {kind === "clip" && <SyncedControls left={leftRef} right={rightRef} isLarge={isLarge} />}
    </div>
  );
}

/** One play / pause button and one slider for both clips; the left clip is the clock. */
function SyncedControls({
  left,
  right,
  isLarge,
}: {
  left: RefObject<HTMLVideoElement | null>;
  right: RefObject<HTMLVideoElement | null>;
  isLarge: boolean;
}) {
  const messages = useMessages();
  const text = messages.versionCompare;
  const [isPlaying, setIsPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);

  useEffect(() => {
    const clock = left.current;
    const follower = right.current;
    if (!clock || !follower) {
      return;
    }
    const handleTime = () => {
      setTime(clock.currentTime);
      const isWithinFollower = clock.currentTime <= (follower.duration || 0);
      if (
        isWithinFollower &&
        Math.abs(follower.currentTime - clock.currentTime) > SYNC_TOLERANCE_SECONDS
      ) {
        follower.currentTime = clock.currentTime;
      }
    };
    const handleMetadata = () => setDuration(clock.duration || 0);
    const handleEnded = () => {
      follower.pause();
      setIsPlaying(false);
    };
    clock.addEventListener("timeupdate", handleTime);
    clock.addEventListener("loadedmetadata", handleMetadata);
    clock.addEventListener("ended", handleEnded);
    if (clock.readyState >= 1) {
      handleMetadata();
    }
    return () => {
      clock.removeEventListener("timeupdate", handleTime);
      clock.removeEventListener("loadedmetadata", handleMetadata);
      clock.removeEventListener("ended", handleEnded);
    };
  }, [left, right]);

  function both(action: (video: HTMLVideoElement) => void) {
    for (const video of [left.current, right.current]) {
      if (video) {
        action(video);
      }
    }
  }

  function togglePlay() {
    if (isPlaying) {
      both((video) => video.pause());
      setIsPlaying(false);
      return;
    }
    if (left.current?.ended) {
      both((video) => {
        video.currentTime = 0;
      });
    }
    both((video) => {
      void video.play().catch(() => setIsPlaying(false));
    });
    setIsPlaying(true);
  }

  return (
    <div className={`flex items-center gap-2 ${isLarge ? "text-media-foreground" : ""}`}>
      <Button size="sm" onClick={togglePlay} data-shortcut="play">
        <Icon name={isPlaying ? "pause" : "play"} />
        {isPlaying ? text.pauseBoth : text.playBoth}
      </Button>
      <input
        type="range"
        min={0}
        max={duration || 0}
        step={0.01}
        value={Math.min(time, duration || 0)}
        aria-label={text.position}
        onChange={(event) => {
          const value = Number(event.target.value);
          setTime(value);
          both((video) => {
            video.currentTime = Math.min(value, video.duration || value);
          });
        }}
        className={`min-w-0 flex-1 accent-primary ${FOCUS_RING}`}
      />
      <span className="timecode shrink-0 text-2xs text-muted">
        {time.toFixed(1)} / {duration.toFixed(1)} s
      </span>
    </div>
  );
}
