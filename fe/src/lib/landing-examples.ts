import { existsSync } from "node:fs";
import path from "node:path";

import { EXAMPLES, type ExampleSlot } from "@/lib/landing-example-slots";

export {
  EXAMPLE_FORMATS,
  EXAMPLES,
  type ExampleFormat,
  type ExampleSlot,
  type ExampleSlotDefinition,
} from "@/lib/landing-example-slots";

/** Server only (it reads `public/`): which example videos and posters exist. */
const EXAMPLES_FOLDER = "landing/examples";
const POSTER_TYPES = ["avif", "webp", "jpg"] as const;

function publicUrl(folder: string, fileName: string): string | null {
  const file = path.join(process.cwd(), "public", folder, fileName);
  return existsSync(file) ? `/${folder}/${fileName}` : null;
}

function posterUrl(folder: string, stem: string): string | null {
  for (const type of POSTER_TYPES) {
    const url = publicUrl(folder, `${stem}.${type}`);
    if (url) {
      return url;
    }
  }
  return null;
}

/** Every slot of `EXAMPLES` with its files (none while the list is empty). */
export function findExamples(): ExampleSlot[] {
  return EXAMPLES.map((example) => ({
    ...example,
    videoUrl: publicUrl(EXAMPLES_FOLDER, `${example.slug}.mp4`),
    posterUrl: posterUrl(EXAMPLES_FOLDER, example.slug),
  }));
}
