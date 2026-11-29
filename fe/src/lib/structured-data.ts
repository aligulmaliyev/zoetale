import type { CatalogRead } from "@/lib/api-client";
import { publicOffers } from "@/lib/pricing";

/**
 * M44: schema.org JSON-LD for the landing and `/pricing` (pure). Only what is true: no
 * ratings or reviews, offers only for prices that can really be bought, no social profiles
 * until they exist.
 */

export function organizationData(siteUrl: string, email: string) {
  return {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: "Zoetale",
    alternateName: "Zoetale AI",
    url: `${siteUrl}/`,
    logo: `${siteUrl}/brand/icon-512.png`,
    email,
  };
}

export function softwareApplicationData(
  siteUrl: string,
  description: string,
  catalog: CatalogRead | null,
) {
  const offers = catalog ? publicOffers(catalog) : [];
  return {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    name: "Zoetale AI",
    applicationCategory: "MultimediaApplication",
    operatingSystem: "Web",
    url: `${siteUrl}/`,
    description,
    ...(offers.length > 0 && {
      offers: offers.map((offer) => ({
        "@type": "Offer",
        name: offer.name,
        price: offer.price,
        priceCurrency: offer.priceCurrency,
        url: `${siteUrl}/pricing`,
      })),
    }),
  };
}

export function faqPageData(items: { question: string; answer: string }[]) {
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: items.map((item) => ({
      "@type": "Question",
      name: item.question,
      acceptedAnswer: { "@type": "Answer", text: item.answer },
    })),
  };
}

/** JSON for a `<script type="application/ld+json">`: `<` escaped, so no text can close it. */
export function jsonLdText(data: unknown): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}
