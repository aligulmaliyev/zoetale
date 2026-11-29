/**
 * M44: example videos on the landing page, kept for later (user decision, 2026-11-21: no
 * example videos for now). While `EXAMPLES` is empty nothing renders a gallery or a slot; the
 * landing shows the illustrated "Try it" demo instead. A slot is a real production with its
 * format and title (a name, the same in every language); its files go in
 * `public/landing/examples/` (see the README there), and `findExamples` in
 * `landing-examples.ts` (server only) finds them.
 */
export const EXAMPLE_FORMATS = ["story", "ad", "explainer", "series"] as const;

export type ExampleFormat = (typeof EXAMPLE_FORMATS)[number];

export interface ExampleSlotDefinition {
  slug: string;
  title: string;
  format: ExampleFormat;
  aspect: "16:9" | "9:16";
}

export const EXAMPLES: readonly ExampleSlotDefinition[] = [];

export interface ExampleSlot extends ExampleSlotDefinition {
  /** Null until the video is dropped into `public/landing/examples/`. */
  videoUrl: string | null;
  posterUrl: string | null;
}
