import type { NextConfig } from "next";

// The browser reaches the API on the app's own origin (`/api/...`), so the session cookie
// and `<video src>` need no cross-site rules; Next.js forwards those requests to the backend.
const API_PROXY_TARGET = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // M48: the Docker image runs `.next/standalone/server.js` (only the files it needs).
  output: "standalone",
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_PROXY_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
