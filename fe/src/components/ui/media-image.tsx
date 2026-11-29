import { mediaUrl } from "@/lib/api-client";
import { thumbnailFileUrl } from "@/lib/thumbnails";

interface MediaImageProps {
  /** An asset `file_url` (relative to the API base; includes the version). */
  fileUrl: string;
  alt: string;
  /** Rendered width at each breakpoint. */
  sizes: string;
  isEager?: boolean;
  /** M36: a small display (at most about 240 px wide): ask for the 320 px thumbnail of
   * images and design views (the API sends the full file when there is none). */
  isThumbnail?: boolean;
  className?: string;
}

/**
 * A generated image served by the API. A plain `<img>`: files come straight from the API
 * (M36: or its stored thumbnail), so `next/image` optimisation does not apply. A neutral
 * background shows in the image's box until it loads.
 */
export function MediaImage({
  fileUrl,
  alt,
  sizes,
  isEager = false,
  isThumbnail = false,
  className = "",
}: MediaImageProps) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- API media, served without resizing.
    <img
      src={mediaUrl(isThumbnail ? thumbnailFileUrl(fileUrl) : fileUrl)}
      alt={alt}
      sizes={sizes}
      loading={isEager ? "eager" : "lazy"}
      decoding="async"
      className={`bg-surface-subtle ${className}`}
    />
  );
}
