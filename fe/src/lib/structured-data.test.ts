import { describe, expect, it } from "vitest";

import type { CatalogRead } from "@/lib/api-client";
import { languageAlternates } from "@/lib/site";
import { faqPageData, jsonLdText, softwareApplicationData } from "@/lib/structured-data";

const catalog = (isDraft: boolean): CatalogRead => ({
  provider: "paddle",
  plans: [
    {
      id: "p",
      code: "starter",
      name: { en: "Starter" },
      description: {},
      is_draft: isDraft,
      prices: [
        { id: "m", interval: "month", amount_usd: "12.00", currency: "USD", is_available: true },
      ],
      entitlements: {},
    },
  ],
  packs: [],
  credit_cost_usd: "0.004",
  credits_per_video_minute: 500,
});

describe("structured data", () => {
  it("has offers only for a published catalog", () => {
    expect(softwareApplicationData("https://z.test", "d", catalog(true))).not.toHaveProperty(
      "offers",
    );
    expect(softwareApplicationData("https://z.test", "d", null)).not.toHaveProperty("offers");
    expect(softwareApplicationData("https://z.test", "d", catalog(false)).offers).toEqual([
      {
        "@type": "Offer",
        name: "Starter",
        price: "12.00",
        priceCurrency: "USD",
        url: "https://z.test/pricing",
      },
    ]);
  });

  it("writes the FAQ as questions and answers, with no way to close the script tag", () => {
    const text = jsonLdText(faqPageData([{ question: "Q</script>", answer: "A" }]));
    expect(text).not.toContain("</script>");
    expect(JSON.parse(text).mainEntity[0]).toEqual({
      "@type": "Question",
      name: "Q</script>",
      acceptedAnswer: { "@type": "Answer", text: "A" },
    });
  });

  it("gives each page an English, an Azerbaijani, and a default URL", () => {
    expect(languageAlternates("/pricing", "az")).toEqual({
      canonical: "/pricing?lang=az",
      languages: { en: "/pricing", az: "/pricing?lang=az", "x-default": "/pricing" },
    });
    expect(languageAlternates("/", "en").canonical).toBe("/");
  });
});
