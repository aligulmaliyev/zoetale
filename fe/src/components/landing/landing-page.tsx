"use client";

import { useRef } from "react";

import { FaqSection } from "@/components/landing/faq-section";
import { HEADLINE, Hero } from "@/components/landing/hero";
import { HowItWorks } from "@/components/landing/how-it-works";
import { JsonLd } from "@/components/landing/json-ld";
import { PricingSection } from "@/components/landing/pricing-section";
import { PublicFooter, PublicHeader } from "@/components/landing/public-chrome";
import { RequestAccessForm } from "@/components/landing/request-access-form";
import { useReveal } from "@/components/landing/reveal";
import { SectionIntro } from "@/components/landing/section-intro";
import { TryItDemo } from "@/components/landing/try-it-demo";
import { Icon, type IconName } from "@/components/ui/icon";
import { Zoe } from "@/components/zoe";
import { useMessages } from "@/i18n/locale-provider";
import type { CatalogRead } from "@/lib/api-client";
import { PUBLIC_SECTION } from "@/lib/public-pages";
import { SITE_URL } from "@/lib/site";
import { organizationData, softwareApplicationData } from "@/lib/structured-data";
import { AccessCtaLink, useHasSession, useIsSignupOpen } from "@/components/landing/session-hint";
import { buttonClasses } from "@/components/ui/button";

type Feature = "cast" | "lipSync" | "voices" | "series" | "languages" | "control";

const FEATURES: { feature: Feature; icon: IconName }[] = [
  { feature: "cast", icon: "users" },
  { feature: "lipSync", icon: "waveform" },
  { feature: "voices", icon: "mic" },
  { feature: "series", icon: "layers" },
  { feature: "languages", icon: "globe" },
  { feature: "control", icon: "checkCircle" },
];

type UseCase = "creators" | "business" | "educators" | "families";

const USE_CASES: { useCase: UseCase; icon: IconName }[] = [
  { useCase: "creators", icon: "film" },
  { useCase: "business", icon: "share" },
  { useCase: "educators", icon: "script" },
  { useCase: "families", icon: "sparkle" },
];

/**
 * M44: the landing page signed-out visitors see at `/`. `catalog` comes from
 * `GET /public/catalog` (null when it cannot be read).
 */
/** M46: the request form, or for a visitor with a session the way into the studio. M47:
 * while sign-up is open, "Start free" in place of the form. */
function FinalCta() {
  const hasSession = useHasSession();
  const isOpen = useIsSignupOpen();
  if (!hasSession && !isOpen) {
    return <RequestAccessForm />;
  }
  return (
    <AccessCtaLink isLanding className={buttonClasses("primary", "lg")}>
      <Icon name="arrowRight" />
    </AccessCtaLink>
  );
}

export function LandingPage({ catalog }: { catalog: CatalogRead | null }) {
  const messages = useMessages();
  const text = messages.landing;
  const isOpen = useIsSignupOpen();
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);

  return (
    <div ref={root} className="flex min-h-full flex-1 flex-col bg-background text-foreground">
      <PublicHeader isLanding />

      <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
        <Hero />
        <HowItWorks />

        <section
          id="features"
          aria-labelledby="features-heading"
          className="scroll-mt-20 border-y border-border bg-surface-inset"
        >
          <div className={`${PUBLIC_SECTION} py-20 sm:py-24`}>
            <SectionIntro
              eyebrow={text.features.eyebrow}
              title={text.features.title}
              intro={text.features.intro}
              headingId="features-heading"
            />
            <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map(({ feature, icon }) => (
                <li key={feature} className="reveal">
                  <article className="flex h-full flex-col gap-3 rounded-card border border-border bg-surface p-6">
                    <span className="flex size-10 items-center justify-center rounded-control border border-border bg-surface-subtle text-foreground">
                      <Icon name={icon} className="size-5" />
                    </span>
                    <h3 className={`${HEADLINE} text-lg`}>{text.features.items[feature].title}</h3>
                    <p className="text-sm leading-6 text-muted-strong">
                      {text.features.items[feature].body}
                    </p>
                  </article>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <TryItDemo />

        <section aria-labelledby="use-cases-heading" className="border-t border-border">
          <div className={`${PUBLIC_SECTION} py-20 sm:py-24`}>
            <SectionIntro
              eyebrow={text.useCases.eyebrow}
              title={text.useCases.title}
              headingId="use-cases-heading"
            />
            <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {USE_CASES.map(({ useCase, icon }) => (
                <li key={useCase} className="reveal">
                  <article className="flex h-full flex-col gap-3 border-t border-border-strong pt-5">
                    <Icon name={icon} className="size-5 text-primary" />
                    <h3 className={`${HEADLINE} text-lg`}>{text.useCases.items[useCase].title}</h3>
                    <p className="text-sm leading-6 text-muted-strong">
                      {text.useCases.items[useCase].body}
                    </p>
                  </article>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <PricingSection catalog={catalog} isLanding />
        <FaqSection />

        <section
          id="request-access"
          aria-labelledby="request-access-heading"
          className="scroll-mt-20 border-t border-border bg-surface-inset"
        >
          <div
            className={`${PUBLIC_SECTION} grid grid-cols-1 gap-10 py-20 sm:py-24 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:items-start`}
          >
            <div className="flex flex-col gap-6">
              <SectionIntro
                eyebrow={isOpen ? text.open.eyebrow : text.cta.eyebrow}
                title={text.cta.title}
                intro={isOpen ? text.open.ctaIntro : text.cta.intro}
                headingId="request-access-heading"
              />
              <Zoe pose="hello" size={128} className="max-sm:size-24!" />
            </div>
            <div className="reveal">
              <FinalCta />
            </div>
          </div>
        </section>
      </main>

      <PublicFooter isLanding />

      <JsonLd data={organizationData(SITE_URL, messages.legal.contactEmail)} />
      <JsonLd data={softwareApplicationData(SITE_URL, messages.app.description, catalog)} />
    </div>
  );
}
