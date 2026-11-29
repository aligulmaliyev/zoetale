import type { AspectRatio } from "@/components/scene-image-card";
import { mediaUrl } from "@/lib/api-client";

const FRAME_CLASSES: Record<AspectRatio, string> = {
  "16:9": "aspect-video w-full",
  "9:16": "mx-auto aspect-[9/16] w-full max-w-sm",
};

interface VideoPlayerProps {
  /** A versioned `file_url`; the server answers Range requests, so seeking works. */
  fileUrl: string;
  aspectRatio: AspectRatio;
  label: string;
}

export function VideoPlayer({ fileUrl, aspectRatio, label }: VideoPlayerProps) {
  return (
    <video
      key={fileUrl}
      controls
      preload="metadata"
      playsInline
      aria-label={label}
      src={mediaUrl(fileUrl)}
      className={`rounded-control bg-media ${FRAME_CLASSES[aspectRatio]}`}
    />
  );
}
