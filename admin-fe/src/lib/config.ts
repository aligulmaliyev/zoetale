/** The studio (fe/), for the panel's "Open the studio" link. */
export const APP_URL = process.env.NEXT_PUBLIC_APP_URL ?? "http://localhost:3000";

/** M48: the release this build is (`NEXT_PUBLIC_APP_VERSION`, `x.y` from release/x.y). */
export const APP_VERSION = (process.env.NEXT_PUBLIC_APP_VERSION ?? "").trim() || "dev";
