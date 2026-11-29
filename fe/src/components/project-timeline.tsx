"use client";

import { useMemo, useRef, useState } from "react";

import { ShotStage, type ShotControls } from "@/components/full-preview-player";
import { ASPECT_LAYOUTS, toAspectRatio } from "@/components/scene-image-card";
import { StatusBadge } from "@/components/status-badge";
import { VideoPlayer } from "@/components/video-player";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useAudioMix } from "@/hooks/use-animation";
import { useMessages } from "@/i18n/locale-provider";
import type { ContentStatus, ProjectRead, SceneRead } from "@/lib/api-client";
import { ambienceMix } from "@/lib/clip-preview";
import { previewSequence } from "@/lib/full-preview";
import { formatDuration } from "@/lib/voiceover";

const TALLY_CLASSES: Record<ContentStatus, string> = {
  draft: "bg-border-strong",
  generating: "bg-info motion-safe:animate-tally",
  pending_approval: "bg-accent",
  approved: "bg-success",
  failed: "bg-danger",
};

/** Where a scene stands: its furthest asset (clip, then image, then audio), else its script. */
export function sceneStatus(scene: SceneRead): ContentStatus {
  return (
    scene.current_clip?.status ??
    scene.current_image?.status ??
    scene.current_audio?.status ??
    scene.script_status
  );
}

/** The scene's length: its clip, else its voiceover; null while neither has been measured. */
function sceneDurationMs(scene: SceneRead): number | null {
  return scene.current_clip?.duration_ms ?? scene.current_audio?.duration_ms ?? null;
}

/** The project as a film strip: one frame per scene; a frame opens its preview. */
export function ProjectTimeline({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const scenes = project.scenes;
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  if (scenes.length === 0) {
    return null;
  }

  const aspectRatio = toAspectRatio(project.aspect_ratio);
  const totalMs = scenes.reduce((sum, scene) => sum + (sceneDurationMs(scene) ?? 0), 0);
  const safeIndex = selectedIndex === null ? null : Math.min(selectedIndex, scenes.length - 1);
  const selectedScene = safeIndex === null ? null : scenes[safeIndex];
  // A scene with a finished clip and approved audio plays as the render will cut and mix it;
  // whether it can does not depend on the ambience mix.
  const isSelectedPlayable =
    selectedScene !== null &&
    previewSequence(project, null).shots.some((shot) => shot.sceneId === selectedScene.id);

  return (
    <section
      aria-labelledby="timeline-heading"
      className="overflow-hidden rounded-card border border-border bg-surface"
    >
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-2">
        <h2 id="timeline-heading" className="slate text-muted">
          {messages.timeline.title}
        </h2>
        <span className="timecode text-xs text-muted-strong">
          {messages.projectList.sceneCount(scenes.length)}
          {totalMs > 0 && ` · ${formatDuration(totalMs)}`}
        </span>
      </header>

      <nav
        aria-label={messages.timeline.scenesLabel}
        className="relative overflow-x-auto bg-surface-inset/60"
      >
        <ol className="flex gap-2 p-3">
          {scenes.map((scene, index) => {
            const isSelected = index === safeIndex;
            const status = sceneStatus(scene);
            const image = scene.current_image;
            return (
              <li key={scene.id} className="shrink-0">
                <button
                  type="button"
                  aria-label={messages.timeline.selectScene(index + 1)}
                  aria-pressed={isSelected}
                  onClick={() => setSelectedIndex(isSelected ? null : index)}
                  className={`group flex flex-col gap-2 rounded-[6px] p-1 text-left ${FOCUS_RING} ${
                    isSelected ? "bg-surface-raised" : "hover:bg-surface-subtle"
                  }`}
                >
                  <span
                    className={`relative block overflow-hidden rounded-[4px] bg-media ${
                      aspectRatio === "9:16" ? "h-20 aspect-[9/16]" : "h-16 aspect-video"
                    } ${isSelected ? "ring-2 ring-foreground" : ""}`}
                  >
                    {image?.file_url ? (
                      <MediaImage
                        fileUrl={image.file_url}
                        alt=""
                        sizes="120px"
                        isThumbnail
                        className="size-full object-cover"
                      />
                    ) : (
                      <span className="flex size-full items-center justify-center text-media-foreground/40">
                        <Icon name="image" className="size-4" />
                      </span>
                    )}
                  </span>
                  <span className="flex items-center gap-2 px-0.5">
                    <span
                      aria-hidden="true"
                      className={`size-1.5 rounded-pill ${TALLY_CLASSES[status]}`}
                    />
                    <span className="timecode text-[0.6875rem] text-muted-strong">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="sr-only">{messages.status[status]}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      {selectedScene && safeIndex !== null && (
        <div className="grid gap-5 border-t border-border p-4 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
          <div aria-live="polite">
            <SelectedMedia
              project={project}
              scene={selectedScene}
              sceneNumber={safeIndex + 1}
              aspectRatio={aspectRatio}
              isPlayable={isSelectedPlayable}
              onSelectScene={setSelectedIndex}
            />
          </div>
          <div className="flex min-w-0 flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold">{messages.scene.heading(safeIndex + 1)}</h3>
              <StatusBadge status={sceneStatus(selectedScene)} />
              {sceneDurationMs(selectedScene) !== null && (
                <span className="timecode text-xs text-muted-strong">
                  {messages.timeline.duration(formatDuration(sceneDurationMs(selectedScene) ?? 0))}
                </span>
              )}
              <button
                type="button"
                onClick={() => setSelectedIndex(null)}
                aria-label={messages.common.dismiss}
                className={`ml-auto rounded-control p-1 text-muted hover:text-foreground ${FOCUS_RING}`}
              >
                <Icon name="close" className="size-4" />
              </button>
            </div>
            <p className="max-w-3xl text-sm leading-6 text-muted-strong">
              {selectedScene.narration || selectedScene.lines.map((line) => line.text).join(" ")}
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

function SelectedMedia({
  project,
  scene,
  sceneNumber,
  aspectRatio,
  isPlayable,
  onSelectScene,
}: {
  project: ProjectRead;
  scene: SceneRead;
  sceneNumber: number;
  aspectRatio: "16:9" | "9:16";
  /** The scene has a finished clip and approved audio (it is a shot of `previewSequence`). */
  isPlayable: boolean;
  onSelectScene: (index: number) => void;
}) {
  const messages = useMessages();
  const clip = scene.current_clip;
  const image = scene.current_image;
  const frameClassName = `${ASPECT_LAYOUTS[aspectRatio].frameClassName} overflow-hidden rounded-control bg-media`;
  const placeholderClassName = `${frameClassName} flex flex-col items-center justify-center gap-2 p-4 text-center text-sm text-media-foreground`;

  if (clip?.status === "generating") {
    return (
      <div role="status" className={`${placeholderClassName} animate-pulse`}>
        <Spinner />
        <span>{messages.clip.generating}</span>
      </div>
    );
  }

  if (clip?.status === "failed") {
    return (
      <div role="alert" className={`${placeholderClassName} bg-danger-surface text-danger-strong`}>
        {messages.clip.failedTitle}
      </div>
    );
  }

  if (clip?.file_url && isPlayable) {
    return (
      <TimelinePlayer
        project={project}
        sceneId={scene.id}
        frameClassName={frameClassName}
        label={messages.clip.playerLabel(sceneNumber, clip.version)}
        onSelectScene={onSelectScene}
      />
    );
  }

  // A clip without approved audio yet: the clip file alone.
  if (clip?.file_url) {
    return (
      <VideoPlayer
        fileUrl={clip.file_url}
        aspectRatio={aspectRatio}
        label={messages.clip.playerLabel(sceneNumber, clip.version)}
      />
    );
  }

  if (image?.file_url) {
    return (
      <div className={frameClassName}>
        <MediaImage
          fileUrl={image.file_url}
          alt={messages.image.alt(sceneNumber, image.version)}
          sizes={ASPECT_LAYOUTS[aspectRatio].sizes}
          className="size-full object-cover"
        />
        <span className="sr-only">{messages.timeline.noClip}</span>
      </div>
    );
  }

  return <div className={placeholderClassName}>{messages.timeline.noMedia}</div>;
}

/**
 * The selected scene as the render will cut and mix it: the muted clip, the scene's approved
 * voiceover or lines, and its kept ambience on one sync (the whole-video preview's
 * `ShotStage`). When the scene ends, the next scene that can play is selected and plays on,
 * so the timeline plays through in order.
 */
function TimelinePlayer({
  project,
  sceneId,
  frameClassName,
  label,
  onSelectScene,
}: {
  project: ProjectRead;
  sceneId: string;
  frameClassName: string;
  label: string;
  onSelectScene: (index: number) => void;
}) {
  const messages = useMessages();
  const mix = useAudioMix();
  const mixKey = mix.data ? JSON.stringify(ambienceMix(mix.data)) : "";
  const projectKey = JSON.stringify(project.scenes);
  const { shots } = useMemo(
    () => previewSequence(project, mixKey ? JSON.parse(mixKey) : null),
    // As in `FullPreviewPlayer`: the scenes' media and statuses decide the shots; a new
    // object with the same content keeps the player (and its position).
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectKey, mixKey, project.format, project.ambient_mode],
  );
  const [isPlaying, setIsPlaying] = useState(false);
  const [position, setPosition] = useState({ sceneId, ms: 0 });
  const controlsRef = useRef<ShotControls>(null);

  const shotIndex = shots.findIndex((item) => item.sceneId === sceneId);
  if (shotIndex === -1) {
    return null;
  }
  const shot = shots[shotIndex];
  const positionMs = position.sceneId === sceneId ? position.ms : 0;
  const playLabel = isPlaying ? messages.clipPreview.pause : messages.clipPreview.play;

  return (
    <div className="flex flex-col gap-2">
      <div className={`relative ${frameClassName}`}>
        <ShotStage
          key={`${shot.sceneId}-${shot.clipUrl}`}
          ref={controlsRef}
          shot={shot}
          label={label}
          autoPlay={isPlaying}
          onPosition={(ms) => setPosition({ sceneId: shot.sceneId, ms })}
          onPlayingChange={setIsPlaying}
          onEnded={() => {
            const next = shots[shotIndex + 1];
            if (next) {
              onSelectScene(next.sceneNumber - 1);
            } else {
              setIsPlaying(false);
            }
          }}
        />
      </div>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          variant="primary"
          aria-label={playLabel}
          onClick={() => controlsRef.current?.toggle()}
        >
          <Icon name={isPlaying ? "pause" : "play"} />
          {playLabel}
        </Button>
        <span aria-live="off" className="timecode text-xs text-muted-strong tabular-nums">
          {formatDuration(positionMs)} / {formatDuration(shot.plan.sceneMs)}
        </span>
      </div>
    </div>
  );
}
