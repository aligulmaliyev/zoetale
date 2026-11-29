import type { Metadata } from "next";

import { FaqSection } from "@/components/landing/faq-section";
import { JsonLd } from "@/components/landing/json-ld";
import { PricingSection } from "@/components/landing/pricing-section";
import { getServerLocale, getServerMessages } from "@/i18n/server";
import { fetchPublicCatalog } from "@/lib/public-catalog";
import { PRICING_HREF } from "@/lib/public-pages";
import { SITE_URL, languageAlternates } from "@/lib/site";
import { organizationData, softwareApplicationData } from "@/lib/structured-data";

export async function generateMetadata(): Promise<Metadata> {
  const messages = await getServerMessages();
  const { title, description } = messages.landing.pricingPage;
  return {
    title,
    description,
    alternates: languageAlternates(PRICING_HREF, await getServerLocale()),
    openGraph: {
      type: "website",
      siteName: messages.app.siteName,
      title: `${title} · ${messages.app.siteName}`,
      description,
      url: PRICING_HREF,
    },
  };
}

/** M44: plans, packs, the comparison table open, and the questions about credits. */
export default async function PricingPage() {
  const [catalog, messages] = await Promise.all([fetchPublicCatalog(), getServerMessages()]);
  return (
    <>
      <PricingSection catalog={catalog} isLanding={false} isFullPage />
      <FaqSection keys={["credits", "commercial", "beta"]} />
      <JsonLd data={organizationData(SITE_URL, messages.legal.contactEmail)} />
      <JsonLd
        data={softwareApplicationData(SITE_URL, messages.landing.pricingPage.description, catalog)}
      />
    </>
  );
}
