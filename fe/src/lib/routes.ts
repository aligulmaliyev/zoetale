/**
 * M46: every path into the studio. The site's root (`/`) is the public landing; the studio
 * lives under `/app`. Write a studio path only here (`routes.project(id).storyboard`), so the
 * prefix and each page's path exist once; `routes.test.ts` fails on a hand-written one.
 *
 * No runtime imports: `next.config.ts` reads `LEGACY_REDIRECTS` from this file.
 */

export const STUDIO_PATH = "/app";

function studio(path = ""): string {
  return `${STUDIO_PATH}${path}`;
}

/** A project's (narration project's or episode's) pages. */
function projectRoutes(projectId: string) {
  const root = studio(`/projects/${projectId}`);
  return {
    root,
    script: `${root}/script`,
    storyboard: `${root}/storyboard`,
    voiceover: `${root}/voiceover`,
    animation: `${root}/animation`,
    render: `${root}/render`,
    music: `${root}/music`,
    /** A stage's page (or `music`) by name. */
    page: (page: string) => `${root}/${page}`,
  };
}

/** A series' pages. */
function seriesRoutes(seriesId: string) {
  const root = studio(`/series/${seriesId}`);
  return {
    root,
    episodes: `${root}/episodes`,
    newEpisode: `${root}/episodes/new`,
    characters: `${root}/characters`,
    locations: `${root}/locations`,
    music: `${root}/music`,
    export: `${root}/export`,
    settings: `${root}/settings`,
    /** A tab of the series by name. */
    tab: (tab: string) => `${root}/${tab}`,
    character: (characterId: string) => `${root}/characters/${characterId}`,
  };
}

export const routes = {
  home: STUDIO_PATH,
  projects: studio("/projects"),
  newProject: studio("/projects/new"),
  /** A new project copying another's settings. */
  newProjectFrom: (projectId: string) =>
    `${studio("/projects/new")}?from=${encodeURIComponent(projectId)}`,
  project: projectRoutes,
  allSeries: studio("/series"),
  newSeries: studio("/series/new"),
  series: seriesRoutes,
  /** The character library. */
  characters: studio("/characters"),
  character: (characterId: string) => studio(`/characters/${characterId}`),
  locations: studio("/locations"),
  music: studio("/music"),
  review: studio("/review"),
  account: studio("/account"),
  storage: studio("/account/storage"),
  /** Plan & billing. */
  billing: studio("/billing"),
  checkout: (sessionId: string) => studio(`/billing/checkout/${sessionId}`),
} as const;

/** True for the studio's own pages (`/app` and below). */
export function isStudioPath(pathname: string): boolean {
  return pathname === STUDIO_PATH || pathname.startsWith(`${STUDIO_PATH}/`);
}

/** A studio path without `/app` (`/` for the studio's home), for matching navigation items. */
export function studioRelative(pathname: string): string {
  return isStudioPath(pathname) ? pathname.slice(STUDIO_PATH.length) || "/" : pathname;
}

const UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

/** A pattern over the studio's paths (`rest` follows `/app`). */
function studioPattern(rest: string): RegExp {
  return new RegExp(`^${STUDIO_PATH}${rest}`);
}

/** Patterns the studio's frame matches the current page with (its title, the active item). */
export const STUDIO_PATTERNS = {
  project: studioPattern(`/projects/(${UUID_PATTERN})`),
  series: studioPattern(`/series/(${UUID_PATTERN})`),
  seriesLocationsOrMusic: studioPattern("/series/[^/]+/(locations|music)$"),
  seriesLocations: studioPattern("/series/[^/]+/locations$"),
  seriesMusic: studioPattern("/series/[^/]+/music$"),
} as const;

/** Where the studio's pages were before M46. Old bookmarks and links get a permanent
 * redirect (308, query kept) to the same page under `/app` (`next.config.ts`). */
export const LEGACY_REDIRECTS: readonly { source: string; destination: string }[] = [
  ...["projects", "series", "characters", "locations", "music", "review"].flatMap((section) => [
    { source: `/${section}`, destination: studio(`/${section}`) },
    { source: `/${section}/:path*`, destination: studio(`/${section}/:path*`) },
  ]),
  { source: "/account/billing", destination: studio("/billing") },
  { source: "/account", destination: studio("/account") },
  { source: "/account/:path*", destination: studio("/account/:path*") },
  { source: "/billing/:path*", destination: studio("/billing/:path*") },
];
