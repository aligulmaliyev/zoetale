import type { MetadataRoute } from "next";

import { DEFAULT_LOCALE } from "@/i18n/locales";
import { getMessages } from "@/i18n/messages";
import { STUDIO_PATH } from "@/lib/routes";

/** The web app manifest: the name (the same in every language), the tagline and description,
 * and the brand icons. */
export default function manifest(): MetadataRoute.Manifest {
  const messages = getMessages(DEFAULT_LOCALE);
  return {
    name: messages.app.siteName,
    short_name: messages.app.name,
    description: `${messages.app.tagline} ${messages.app.description}`,
    start_url: STUDIO_PATH,
    display: "standalone",
    background_color: "#0e0f12",
    theme_color: "#0e0f12",
    icons: [
      { src: "/brand/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/brand/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
