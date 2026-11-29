/**
 * M44: the four ideas of the landing's hero mockup and "Try it" demo. Their pictures are the
 * storyboard frames of four real Zoetale projects (Script and Storyboard;
 * `plans/brand/illustrations/REAL-PROJECTS.md`, exported from `zoetale/web/` to
 * `public/landing/illustrations/`), shown with the "Made with Zoetale" label. Their texts
 * (title, the four scenes' narration, which the frames follow) are in the catalogues,
 * `landing.ideas`.
 */
export const IDEAS = ["lamb", "cafe", "water", "lighthouse"] as const;

export type Idea = (typeof IDEAS)[number];

const FOLDER = "/landing/illustrations";

/**
 * The version of the landing's pictures (the ideas' frames and the stage screenshots), sent as
 * `?v=`: a picture replaced under the same name would otherwise come back from the image
 * optimiser's and the browser's caches. Raise it whenever one is replaced; `next.config.ts`
 * allows exactly this query on `/landing/` (Next 16's `images.localPatterns`).
 */
export const LANDING_IMAGES_SEARCH = "?v=2";

/** A wide crop of frame 1, 1920×800 (2.4:1): the hero pans across it, the demo's "Animation" too. */
export const PANORAMA_SIZE = { width: 1920, height: 800 } as const;

/** One storyboard frame, 1280×720 (16:9): one scene's approved image. */
export const FRAME_SIZE = { width: 1280, height: 720 } as const;

export const FRAME_NUMBERS = [1, 2, 3, 4] as const;

export function panoramaUrl(idea: Idea): string {
  return `${FOLDER}/${idea}-panorama.webp${LANDING_IMAGES_SEARCH}`;
}

export function frameUrl(idea: Idea, frame: (typeof FRAME_NUMBERS)[number]): string {
  return `${FOLDER}/${idea}-frame${frame}.webp${LANDING_IMAGES_SEARCH}`;
}

/** The sign-in card's picture (M40's media panel without a clip). */
export const SIGN_IN_ILLUSTRATION = frameUrl("lamb", 1);
