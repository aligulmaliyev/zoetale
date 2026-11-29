import type { MetadataRoute } from "next";

import { PRICING_HREF, PUBLIC_PAGES } from "@/lib/public-pages";
import { SITE_URL, localizedPath } from "@/lib/site";

/** One page in both languages: its English URL, with the Azerbaijani one as an alternate. */
function withLanguages(path: string) {
  return {
    url: `${SITE_URL}${path}`,
    alternates: {
      languages: {
        en: `${SITE_URL}${localizedPath(path, "en")}`,
        az: `${SITE_URL}${localizedPath(path, "az")}`,
      },
    },
  };
}

/** The landing, pricing (M44), and the public pages. */
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { ...withLanguages("/"), changeFrequency: "weekly", priority: 1 },
    { ...withLanguages(PRICING_HREF), changeFrequency: "weekly", priority: 0.8 },
    ...PUBLIC_PAGES.map((page) => ({
      ...withLanguages(page.href),
      changeFrequency: "monthly" as const,
      priority: 0.5,
    })),
  ];
}
