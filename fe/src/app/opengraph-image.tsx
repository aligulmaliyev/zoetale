import { getMessages } from "@/i18n/messages";
import { OG_SIZE, brandOgImage } from "@/lib/og-image";

/** M44: the landing's social preview (English, the default language). */
const messages = getMessages("en");

export const alt = `${messages.app.siteName}: ${messages.app.tagline}`;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function Image() {
  const { stages } = messages.landing;
  const line = [stages.script, stages.storyboard, stages.voice, stages.animation, stages.render];
  return brandOgImage(messages.app.tagline, line.join(" → "));
}
