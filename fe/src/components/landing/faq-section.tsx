"use client";

import { JsonLd } from "@/components/landing/json-ld";
import { SectionIntro } from "@/components/landing/section-intro";
import { useIsSignupOpen } from "@/components/landing/session-hint";
import { FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import { PUBLIC_SECTION } from "@/lib/public-pages";
import { faqPageData } from "@/lib/structured-data";

export type FaqKey = keyof Messages["landing"]["faq"]["items"];

/** M44: the FAQ as an accordion, with its `FAQPage` JSON-LD. `keys` picks the questions. */
export function FaqSection({ keys }: { keys?: readonly FaqKey[] }) {
  const messages = useMessages();
  const text = messages.landing.faq;
  const isOpen = useIsSignupOpen();
  const items = (keys ?? (Object.keys(text.items) as FaqKey[])).map((key) => ({
    key,
    ...text.items[key],
    // M47: "Can anyone sign up?" answers yes while sign-up is open.
    ...(key === "beta" && isOpen ? { answer: messages.landing.open.faqAnswer } : {}),
  }));
  return (
    <section id="faq" aria-labelledby="faq-heading" className="scroll-mt-20 border-t border-border">
      <div
        className={`${PUBLIC_SECTION} grid grid-cols-1 gap-10 py-20 sm:py-24 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]`}
      >
        <SectionIntro eyebrow={text.eyebrow} title={text.title} headingId="faq-heading" />
        <div className="reveal divide-y divide-border border-y border-border">
          {items.map((item) => (
            <details key={item.key} className="group py-1">
              <summary
                className={`flex cursor-pointer list-none items-center justify-between gap-4 rounded-control py-4 text-base font-medium [&::-webkit-details-marker]:hidden ${FOCUS_RING}`}
              >
                {item.question}
                <Icon
                  name="chevronDown"
                  className="size-4 shrink-0 text-muted transition-transform group-open:rotate-180 motion-reduce:transition-none"
                />
              </summary>
              <p className="pb-5 text-sm leading-7 text-muted-strong">{item.answer}</p>
            </details>
          ))}
        </div>
      </div>
      <JsonLd data={faqPageData(items)} />
    </section>
  );
}
