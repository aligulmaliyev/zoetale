import type { MetadataRoute } from "next";

import { STUDIO_PATH } from "@/lib/routes";
import { SITE_URL } from "@/lib/site";

/** The landing and the public pages may be crawled; the studio itself needs a sign-in. */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // M46: the whole studio lives under /app.
      disallow: ["/api/", STUDIO_PATH, "/sign-in", "/confirm-age"],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
