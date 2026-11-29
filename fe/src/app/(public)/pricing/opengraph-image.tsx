import { getMessages } from "@/i18n/messages";
import { OG_SIZE, brandOgImage } from "@/lib/og-image";

/** M44: the pricing page's social preview (English, the default language). */
const messages = getMessages("en");

export const alt = `${messages.landing.pricingPage.title} · ${messages.app.siteName}`;
export const size = OG_SIZE;
export const contentType = "image/png";

export default function Image() {
  return brandOgImage(messages.landing.pricing.title, messages.landing.pricing.intro);
}
