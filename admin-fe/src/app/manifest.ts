import type { MetadataRoute } from "next";

import { DEFAULT_LOCALE } from "@/i18n/locales";
import { getMessages } from "@/i18n/messages";

/** The web app manifest: the panel's name (the same in every language) and the brand icons. */
export default function manifest(): MetadataRoute.Manifest {
  const messages = getMessages(DEFAULT_LOCALE);
  return {
    name: messages.app.title,
    short_name: messages.app.name,
    description: messages.app.description,
    start_url: "/",
    display: "standalone",
    background_color: "#0e0f12",
    theme_color: "#0e0f12",
    icons: [
      { src: "/brand/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/brand/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
