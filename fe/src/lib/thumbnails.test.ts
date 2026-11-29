import { describe, expect, it } from "vitest";

import { thumbnailFileUrl } from "@/lib/thumbnails";

describe("thumbnailFileUrl", () => {
  it("asks for the thumbnail of images and design views", () => {
    expect(thumbnailFileUrl("/assets/images/a1/file?v=3")).toBe(
      "/assets/images/a1/file?v=3&size=thumb",
    );
    expect(thumbnailFileUrl("/assets/character-designs/b2/file")).toBe(
      "/assets/character-designs/b2/file?size=thumb",
    );
  });

  it("keeps every other file as it is", () => {
    for (const url of [
      "/assets/clips/c3/file?v=1&kind=review_frame&frame=2",
      "/characters/d4/photos/e5/file",
      "/locations/f6/file",
      "/assets/images/a1/file?v=3&size=thumb",
      "https://example.com/preview.png",
    ]) {
      expect(thumbnailFileUrl(url)).toBe(url);
    }
  });
});
