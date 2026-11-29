"use client";

import Image from "next/image";
import { useEffect, useState } from "react";

import { LogoSting } from "@/components/brand";
import { IllustratedLabel, StageTrack, Waveform } from "@/components/landing/illustrated";
import { MediaFrame } from "@/components/media-frame";
import { buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Zoe } from "@/components/zoe";
import { usePrefersReducedMotion } from "@/hooks/use-reduced-motion";
import { useMessages } from "@/i18n/locale-provider";
import { IDEAS, panoramaUrl } from "@/lib/landing-ideas";
import { PUBLIC_SECTION } from "@/lib/public-pages";
import { AccessCtaLink, useIsSignupOpen } from "@/components/landing/session-hint";

export const HEADLINE = "font-display font-semibold tracking-[-0.02em]";

/**
 * The mockup's steps: 0 script (the line types in), 1 storyboard (the picture fades in),
 * 2 voice (the waveform plays), 3 animation (the picture pans), 4 render, 5 "Render ready".
 * About 11 s per idea.
 */
const STEP_MS = [2000, 1800, 1800, 1800, 1000, 2400] as const;
const READY = STEP_MS.length - 1;

/** How long the first idea's finished state stays before the loop starts. */
const FIRST_HOLD_MS = 3000;

/**
 * M44: the hero: the tagline as the headline, one sentence, "Request access" and "See how it
 * works" (to the Try it demo), and a live miniature of the studio.
 */
export function Hero() {
  const messages = useMessages();
  const text = messages.landing;
  const isOpen = useIsSignupOpen();
  return (
    <section aria-labelledby="hero-heading" className="border-b border-border">
      <div
        className={`${PUBLIC_SECTION} grid grid-cols-1 gap-12 pt-12 pb-16 sm:pt-16 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:items-center lg:gap-14 lg:pt-20 lg:pb-24`}
      >
        <div className="flex max-w-xl flex-col gap-6">
          <LogoSting size="xl" className="self-start" />
          <p className="slate inline-flex items-center gap-2 text-muted">
            <span aria-hidden="true" className="size-1.5 rounded-pill bg-primary" />
            {isOpen ? text.open.eyebrow : text.hero.eyebrow}
          </p>
          <h1
            id="hero-heading"
            className={`${HEADLINE} text-5xl leading-[1.02] sm:text-6xl xl:text-[4rem] xl:leading-[3.75rem]`}
          >
            {messages.app.tagline}
          </h1>
          <p className="max-w-lg text-base leading-7 text-muted-strong sm:text-lg sm:leading-8">
            {text.hero.intro}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <AccessCtaLink isLanding className={buttonClasses("primary", "lg")}>
              <Icon name="arrowRight" />
            </AccessCtaLink>
            <a href="#try" className={buttonClasses("ghost", "lg")}>
              <Icon name="play" className="size-3.5" />
              {text.hero.watch}
            </a>
          </div>
          <p className="border-t border-border pt-5 text-xs text-muted">
            {isOpen ? text.open.heroNote : text.hero.note}
          </p>
        </div>
        <StudioMockup />
      </div>
    </section>
  );
}

/**
 * A miniature studio built from the studio's own pieces (MediaFrame, the stage track, a scene
 * card): one scene fills in step by step, a new idea each loop. The server and a viewer who
 * asks for reduced motion get the first idea finished, and it stays so. Decorative: the
 * figure's label says what it shows.
 */
function StudioMockup() {
  const messages = useMessages();
  const text = messages.landing;
  const isReducedMotion = usePrefersReducedMotion();
  const [frame, setFrame] = useState({ idea: 0, step: READY as number });
  const [typed, setTyped] = useState({ idea: 0, count: 0 });
  /** Only the first panorama loads with the page (the LCP, fetched first); the others once the
   * loop starts. */
  const [loadedIdeas, setLoadedIdeas] = useState(1);

  useEffect(() => {
    if (isReducedMotion) {
      return;
    }
    let timer: ReturnType<typeof setTimeout>;
    const show = (idea: number, step: number) => {
      setFrame({ idea, step });
      setLoadedIdeas(IDEAS.length);
      const next = step < READY ? [idea, step + 1] : [(idea + 1) % IDEAS.length, 0];
      timer = setTimeout(() => show(next[0], next[1]), STEP_MS[step]);
    };
    timer = setTimeout(() => show(1, 0), FIRST_HOLD_MS);
    return () => clearTimeout(timer);
  }, [isReducedMotion]);

  const { idea, step } = isReducedMotion ? { idea: frame.idea, step: READY } : frame;
  const line = text.ideas[IDEAS[idea]].lines[0];
  const isTyping = step === 0 && !isReducedMotion;

  useEffect(() => {
    if (!isTyping) {
      return;
    }
    const perCharacter = (STEP_MS[0] - 300) / line.length;
    let count = 0;
    const interval = setInterval(() => {
      count += 1;
      setTyped({ idea, count });
      if (count >= line.length) {
        clearInterval(interval);
      }
    }, perCharacter);
    return () => clearInterval(interval);
  }, [isTyping, idea, line]);

  const shownLine = isTyping ? line.slice(0, typed.idea === idea ? typed.count : 0) : line;

  return (
    <figure
      aria-label={text.hero.visualLabel}
      className="relative overflow-hidden rounded-card border border-border bg-surface shadow-high"
    >
      {/* The landing's one hero accent: the brand gradient as a line of light on top. */}
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 z-20 h-0.5 bg-(image:--brand-gradient)"
      />
      <div aria-hidden="true">
        <MediaFrame className="aspect-video">
          {IDEAS.slice(0, loadedIdeas).map((item, index) => {
            const isCurrent = index === idea;
            return (
              <div
                key={item}
                className={`absolute inset-0 transition-opacity duration-500 motion-reduce:transition-none ${
                  isCurrent && step >= 1 ? "opacity-100" : "opacity-0"
                }`}
              >
                {/* 2.4:1 in a 16:9 frame: 135 % wide, so "animation" can pan across it. */}
                <div
                  className={`pan-strip absolute inset-y-0 left-0 w-[135%] ${
                    !isCurrent || step >= 3 ? "pan-across" : ""
                  }`}
                >
                  <Image
                    src={panoramaUrl(item)}
                    alt=""
                    fill
                    sizes="(min-width: 1024px) 900px, 135vw"
                    loading={index === 0 ? "eager" : "lazy"}
                    fetchPriority={index === 0 ? "high" : "auto"}
                    className="object-cover"
                  />
                </div>
              </div>
            );
          })}
          {step === 0 && (
            <div className="absolute inset-0 flex items-center justify-center p-6 text-center">
              <p className={`${HEADLINE} text-lg text-media-foreground/70 sm:text-2xl`}>
                {text.ideas[IDEAS[idea]].title}
              </p>
            </div>
          )}
          <span className="slate absolute top-3 left-6 z-10 text-media-foreground/80">
            {text.mockup.scene}
          </span>
          <IllustratedLabel className="absolute top-3 right-6" />
          {step === READY && (
            <div className="absolute right-3 bottom-2 z-10 flex items-end gap-2">
              <span className="mb-3 inline-flex items-center gap-1.5 rounded-pill bg-success-surface px-2.5 py-1 text-xs font-medium text-success-strong">
                <Icon name="checkCircle" className="size-3.5" />
                {text.mockup.renderReady}
              </span>
              <Zoe pose="happy" size={72} ground="dark" />
            </div>
          )}
        </MediaFrame>
        <div className="flex flex-col gap-3 border-t border-border bg-surface-subtle p-3 sm:p-4">
          <div className="grid">
            {/* Every idea's line, invisible, so the card keeps the height of the longest. */}
            {IDEAS.map((item) => (
              <p
                key={item}
                className="invisible col-start-1 row-start-1 text-sm leading-6 sm:text-base"
              >
                {text.ideas[item].lines[0]}
              </p>
            ))}
            <p className="col-start-1 row-start-1 text-sm leading-6 text-foreground sm:text-base">
              {shownLine}
              {isTyping && (
                <span className="ml-0.5 inline-block h-4 w-0.5 translate-y-0.5 animate-pulse bg-primary" />
              )}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <span className="slate shrink-0 text-muted">{text.mockup.voice}</span>
            <Waveform isPlaying={step === 2 && !isReducedMotion} isQuiet={step < 2} />
          </div>
          <StageTrack active={step} />
        </div>
      </div>
    </figure>
  );
}
