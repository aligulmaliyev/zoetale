"use client";

import Image from "next/image";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { HEADLINE } from "@/components/landing/hero";
import { STAGES } from "@/components/landing/illustrated";
import { LANDING_IMAGES_SEARCH } from "@/lib/landing-ideas";
import { SectionIntro } from "@/components/landing/section-intro";
import { MediaFrame } from "@/components/media-frame";
import { Icon, type IconName } from "@/components/ui/icon";
import { usePrefersReducedMotion } from "@/hooks/use-reduced-motion";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { Locale } from "@/i18n/locales";
import { PUBLIC_SECTION } from "@/lib/public-pages";

type Stage = (typeof STAGES)[number];

const ICONS: Record<Stage, IconName> = {
  script: "script",
  storyboard: "image",
  voice: "mic",
  animation: "clapper",
  render: "render",
};

/** Screenshots of a real demo project in our own studio at each stage, in both interface
 * languages and themes (`public/landing/stages/`, 1232×720; how they were made: its README). */
const SHOT = { width: 1232, height: 720 } as const;

const THEMES = ["dark", "light"] as const;

type ShotTheme = (typeof THEMES)[number];

function shotUrl(stage: Stage, locale: Locale, theme: ShotTheme): string {
  const name = stage === "voice" ? "voiceover" : stage;
  return `/landing/stages/${name}-${locale}-${theme}.webp${LANDING_IMAGES_SEARCH}`;
}

const SCROLL_TIMELINE = "(animation-timeline: view())";

function subscribeNever(): () => void {
  return () => undefined;
}

/** True where the browser has scroll-driven animations; false on the server, so the first
 * paint is the layout that works everywhere. */
function useHasScrollTimeline(): boolean {
  return useSyncExternalStore(
    subscribeNever,
    () => typeof CSS !== "undefined" && CSS.supports(SCROLL_TIMELINE),
    () => false,
  );
}

/** One stage's screenshot in both themes; CSS shows the current theme's (`globals.css`), and
 * the hidden one is never downloaded (native lazy loading skips `display: none`). */
function StageShot({
  stage,
  alt,
  sizes,
  className,
  isHidden = false,
}: {
  stage: Stage;
  alt: string;
  sizes: string;
  className: string;
  isHidden?: boolean;
}) {
  const { locale } = useLocale();
  return (
    <>
      {THEMES.map((theme) => (
        <Image
          key={theme}
          src={shotUrl(stage, locale, theme)}
          alt={isHidden ? "" : alt}
          aria-hidden={isHidden ? true : undefined}
          width={SHOT.width}
          height={SHOT.height}
          sizes={sizes}
          className={`${className} ${theme === "dark" ? "theme-dark-only" : "theme-light-only"}`}
        />
      ))}
    </>
  );
}

/**
 * M44: the five stages. Where the browser links animation to scrolling (and motion is
 * allowed), wide screens keep the studio's screenshot in view and follow the stage in the
 * middle of the screen. Everywhere else, and on narrow screens, each stage shows its own
 * screenshot next to it (beside it on wide screens, under it on narrow ones), so no step is
 * ever left without its picture.
 */
export function HowItWorks() {
  const messages = useMessages();
  const text = messages.landing.how;
  const stages = messages.landing.stages;
  const [active, setActive] = useState<Stage>("script");
  const list = useRef<HTMLOListElement>(null);
  const isReducedMotion = usePrefersReducedMotion();
  const hasScrollTimeline = useHasScrollTimeline();
  const isSequence = hasScrollTimeline && !isReducedMotion;

  useEffect(() => {
    const element = list.current;
    if (!isSequence || !element || typeof IntersectionObserver === "undefined") {
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setActive((entry.target as HTMLElement).dataset.stage as Stage);
          }
        }
      },
      { rootMargin: "-45% 0px -45% 0px" },
    );
    for (const item of element.querySelectorAll<HTMLElement>("[data-stage]")) {
      observer.observe(item);
    }
    return () => observer.disconnect();
  }, [isSequence]);

  return (
    <section id="how" aria-labelledby="how-heading" className="scroll-mt-20">
      <div className={`${PUBLIC_SECTION} py-20 sm:py-24`}>
        <SectionIntro
          eyebrow={text.eyebrow}
          title={text.title}
          intro={text.intro}
          headingId="how-heading"
        />
        <div
          data-layout={isSequence ? "sequence" : "stacked"}
          className={`mt-12 grid grid-cols-1 gap-10 ${
            isSequence ? "lg:grid-cols-[minmax(0,0.75fr)_minmax(0,1.25fr)] lg:gap-14" : ""
          }`}
        >
          <ol ref={list} className={`flex flex-col gap-6 ${isSequence ? "lg:gap-0" : "lg:gap-10"}`}>
            {STAGES.map((stage, index) => {
              const isActive = isSequence ? stage === active : true;
              return (
                <li
                  key={stage}
                  data-stage={stage}
                  aria-current={isSequence && isActive ? "step" : undefined}
                  className={`reveal grid grid-cols-1 gap-4 ${
                    isSequence
                      ? "lg:min-h-[44vh] lg:content-center"
                      : "lg:grid-cols-[minmax(0,0.75fr)_minmax(0,1.25fr)] lg:items-center lg:gap-14"
                  }`}
                >
                  <div
                    className={`flex gap-4 rounded-card border p-5 transition-colors duration-300 motion-reduce:transition-none ${
                      isActive ? "border-border-strong bg-surface" : "border-transparent"
                    }`}
                  >
                    <span
                      className={`flex size-10 shrink-0 items-center justify-center rounded-control border transition-colors duration-300 motion-reduce:transition-none ${
                        isActive
                          ? "border-info bg-info-surface text-info-strong"
                          : "border-border bg-surface-subtle text-muted-strong"
                      }`}
                    >
                      <Icon name={ICONS[stage]} className="size-5" />
                    </span>
                    <div className="flex flex-col gap-2">
                      <h3 className={`${HEADLINE} flex items-baseline gap-3 text-xl`}>
                        <span className="timecode text-xs font-normal text-muted">
                          {String(index + 1).padStart(2, "0")}
                        </span>
                        {stages[stage]}
                      </h3>
                      <p className="text-sm leading-6 text-muted-strong">{text.steps[stage]}</p>
                      <span className="inline-flex items-center gap-2 text-xs font-medium text-success-strong">
                        <Icon name="checkCircle" className="size-3.5" />
                        {text.gate}
                      </span>
                    </div>
                  </div>
                  <MediaFrame
                    className={`aspect-[1232/720] rounded-card border border-border ${
                      isSequence ? "lg:hidden" : "lg:shadow-high"
                    }`}
                    hasMarks={false}
                  >
                    <StageShot
                      stage={stage}
                      alt={text.shotAlt(stages[stage])}
                      sizes={
                        isSequence
                          ? "(min-width: 1024px) 1px, (min-width: 640px) 600px, 100vw"
                          : "(min-width: 1024px) 640px, (min-width: 640px) 600px, 100vw"
                      }
                      className="size-full object-cover"
                    />
                  </MediaFrame>
                </li>
              );
            })}
          </ol>
          {isSequence && (
            <div className="hidden lg:block">
              <div className="sticky top-[calc(50vh-11rem)]">
                <MediaFrame
                  className="aspect-[1232/720] rounded-card border border-border shadow-high"
                  hasMarks={false}
                >
                  {STAGES.map((stage) => (
                    <StageShot
                      key={stage}
                      stage={stage}
                      alt={text.shotAlt(stages[stage])}
                      isHidden={stage !== active}
                      sizes="(min-width: 1024px) 640px, 1px"
                      className={`absolute inset-0 size-full object-cover transition-opacity duration-500 ${
                        stage === active ? "opacity-100" : "opacity-0"
                      }`}
                    />
                  ))}
                </MediaFrame>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
