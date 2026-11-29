import type { NextConfig } from "next";

import { LANDING_IMAGES_SEARCH } from "./src/lib/landing-ideas";
import { LEGACY_REDIRECTS } from "./src/lib/routes";

// The browser reaches the API on the app's own origin (`/api/...`), so the session cookie
// and `<video src>` need no cross-site rules; Next.js forwards those requests to the backend.
const API_PROXY_TARGET = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // M48: the Docker image runs `.next/standalone/server.js` (only the files it needs).
  output: "standalone",
  // The landing's pictures carry their version (`?v=`), so a replaced one is never served from
  // a cache; every other local image has no query string.
  images: {
    localPatterns: [
      { pathname: "/landing/**", search: LANDING_IMAGES_SEARCH },
      { pathname: "/**", search: "" },
    ],
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_PROXY_TARGET}/api/:path*` }];
  },
  // M46: the studio moved under /app; old bookmarks and links still open the same page
  // (308, query string kept).
  async redirects() {
    return LEGACY_REDIRECTS.map((redirect) => ({ ...redirect, permanent: true }));
  },
};

export default nextConfig;
