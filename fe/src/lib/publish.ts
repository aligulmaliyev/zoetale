import type { PublishKitRead } from "@/lib/api-client";
import { formatDuration } from "@/lib/voiceover";

/** YouTube chapters: one "m:ss Title" line each, the first at 0:00. */
export function chapterLines(kit: Pick<PublishKitRead, "chapters">): string {
  return kit.chapters
    .map((chapter) => `${formatDuration(chapter.start_ms)} ${chapter.title}`)
    .join("\n");
}

/** The description to paste: the text, then the chapters when there are any. */
export function descriptionWithChapters(
  kit: Pick<PublishKitRead, "description" | "chapters">,
): string {
  const chapters = chapterLines(kit);
  return chapters ? `${kit.description.trim()}\n\n${chapters}` : kit.description.trim();
}

/** Tags typed as "a, b, c". */
export function parseTags(value: string): string[] {
  return value
    .split(",")
    .map((tag) => tag.trim())
    .filter((tag) => tag !== "");
}
