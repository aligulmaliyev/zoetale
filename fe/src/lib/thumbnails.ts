/** M36: the API serves a 320 px JPEG of a scene image, an end frame, or a character design
 * view with `size=thumb` (the full file when the job made none). Other files (photos,
 * locations, style images, clip frames) have no thumbnail and keep their URL. */
const THUMBNAIL_ASSETS = /^\/assets\/(images|character-designs)\/[^/?]+\/file(\?|$)/;

/** The thumbnail URL of an asset `file_url`, or the URL unchanged when it has none. */
export function thumbnailFileUrl(fileUrl: string): string {
  if (!THUMBNAIL_ASSETS.test(fileUrl) || /[?&]size=/.test(fileUrl)) {
    return fileUrl;
  }
  return `${fileUrl}${fileUrl.includes("?") ? "&" : "?"}size=thumb`;
}
