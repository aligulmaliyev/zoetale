"use client";

import Image from "next/image";
import { useEffect, useState } from "react";

import { HEADLINE } from "@/components/landing/hero";
import { IllustratedLabel, STAGES, StageTrack, Waveform } from "@/components/landing/illustrated";
import { SectionIntro } from "@/components/landing/section-intro";
import { MediaFrame } from "@/components/media-frame";
import { buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Zoe } from "@/components/zoe";
import { usePrefersReducedMotion } from "@/hooks/use-reduced-motion";
import { useMessages } from "@/i18n/locale-provider";
import { FRAME_NUMBERS, IDEAS, frameUrl, panoramaUrl, type Idea } from "@/lib/landing-ideas";
import { PUBLIC_SECTION } from "@/lib/public-pages";
import { AccessCtaLink } from "@/components/landing/session-hint";

/**
 * When each event of a run happens (ms after "Make it"): the four script lines, the four
 * storyboard frames, the voice, the animation, the render, and done. About 8 s.
 */
const EVENT_MS = [0, 350, 700, 1050, 1600, 1950, 2300, 2650, 3200, 4800, 6400, 8000] as const;
const DONE = EVENT_MS.length;

/** Which stage (index in STAGES) is lit after `progress` events; STAGES.length when done. */
function stageOf(progress: number): number {
  if (progress <= 4) return 0;
  if (progress <= 8) return 1;
  return Math.min(progress - 7, STAGES.length);
}

/**
 * M44: "Try it": the visitor picks one of four ideas and presses "Make it"; Zoe walks through
 * the five stages with the idea's script and its storyboard frames, made in Zoetale. No API
 * call, nothing generated: a permanent label says "Made with Zoetale". Under reduced motion "Make
 * it" shows the finished result at once.
 */
export function TryItDemo() {
  const messages = useMessages();
  const text = messages.landing;
  const isReducedMotion = usePrefersReducedMotion();
  const [idea, setIdea] = useState<Idea>(IDEAS[0]);
  /** The run in progress: its number (a new run restarts the timers) and events passed. */
  const [run, setRun] = useState<{ id: number; progress: number } | null>(null);

  useEffect(() => {
    if (!run || run.progress > 0) {
      return;
    }
    if (isReducedMotion) {
      const timer = setTimeout(() => setRun({ id: run.id, progress: DONE }), 0);
      return () => clearTimeout(timer);
    }
    const timers = EVENT_MS.map((at, index) =>
      setTimeout(() => setRun({ id: run.id, progress: index + 1 }), at),
    );
    return () => timers.forEach(clearTimeout);
    // A run's timers start once, when it starts; its own updates must not restart them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run?.id]);

  const progress = run?.progress ?? 0;
  const isRunning = run !== null && progress < DONE;
  const isDone = progress >= DONE;
  const stage = stageOf(progress);
  const linesShown = Math.min(progress, 4);
  const framesShown = Math.max(0, Math.min(progress - 4, 4));
  const ideaText = text.ideas[idea];

  const start = () => setRun({ id: (run?.id ?? 0) + 1, progress: 0 });
  const pick = (next: Idea) => {
    setIdea(next);
    setRun(null);
  };

  const status = isDone
    ? text.demo.done
    : run
      ? text.demo.progress(text.stages[STAGES[Math.min(stage, STAGES.length - 1)]])
      : text.demo.waiting;

  return (
    <section id="try" aria-labelledby="try-heading" className="scroll-mt-20 border-t border-border">
      <div className={`${PUBLIC_SECTION} py-20 sm:py-24`}>
        <SectionIntro
          eyebrow={text.demo.eyebrow}
          title={text.demo.title}
          intro={text.demo.intro}
          headingId="try-heading"
        />
        <div className="mt-12 grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,0.75fr)_minmax(0,1.25fr)] lg:items-start">
          <div className="flex flex-col gap-4">
            <fieldset className="flex flex-col gap-2">
              <legend className="slate mb-2 text-muted">{text.demo.ideaLabel}</legend>
              {IDEAS.map((item) => {
                const isChosen = item === idea;
                return (
                  <label
                    key={item}
                    className={`flex cursor-pointer items-center gap-3 rounded-card border p-3 transition-colors has-focus-visible:ring-2 has-focus-visible:ring-focus motion-reduce:transition-none ${
                      isChosen
                        ? "border-primary bg-primary-soft"
                        : "border-border bg-surface hover:border-border-strong"
                    }`}
                  >
                    <input
                      type="radio"
                      name="try-idea"
                      value={item}
                      checked={isChosen}
                      onChange={() => pick(item)}
                      className="sr-only"
                    />
                    <span className="relative aspect-video w-20 shrink-0 overflow-hidden rounded-control bg-media">
                      <Image
                        src={frameUrl(item, 1)}
                        alt=""
                        fill
                        sizes="80px"
                        className="object-cover"
                      />
                    </span>
                    <span className="flex min-w-0 flex-col">
                      <span className="text-xs text-muted">{text.ideas[item].kind}</span>
                      <span className="text-sm font-medium text-foreground">
                        {text.ideas[item].title}
                      </span>
                    </span>
                  </label>
                );
              })}
            </fieldset>
            <button
              type="button"
              onClick={start}
              disabled={isRunning}
              className={`${buttonClasses("primary", "lg")} self-start`}
            >
              <Icon name={isDone ? "refresh" : "sparkle"} />
              {isRunning ? text.demo.making : isDone ? text.demo.again : text.demo.make}
            </button>
            <p className="text-xs text-muted">{text.demo.label}</p>
          </div>

          <div className="overflow-hidden rounded-card border border-border bg-surface shadow-mid">
            <div className="border-b border-border bg-surface-subtle p-3 sm:p-4">
              <StageTrack active={run ? stage : -1} />
            </div>
            <div className="flex flex-col gap-4 p-3 sm:p-4">
              <div className="flex items-center gap-3">
                <Zoe
                  pose={isDone ? "happy" : isRunning ? "working" : "idle"}
                  size={64}
                  animated={run !== null}
                />
                <p role="status" className="text-sm font-medium text-foreground">
                  {status}
                </p>
              </div>

              <MediaFrame className="aspect-video rounded-control">
                <MainView idea={idea} progress={progress} framesShown={framesShown} />
                <IllustratedLabel className="absolute top-3 right-6" />
              </MediaFrame>

              <ol className="grid grid-cols-4 gap-2" aria-label={text.stages.storyboard}>
                {FRAME_NUMBERS.map((number, index) => (
                  <li
                    key={number}
                    className="relative aspect-video overflow-hidden rounded-control border border-dashed border-border-strong bg-surface-inset"
                  >
                    {index < framesShown && (
                      <Image
                        key={`${idea}-${run?.id}`}
                        src={frameUrl(idea, number)}
                        alt=""
                        fill
                        sizes="(min-width: 1024px) 160px, 25vw"
                        loading="eager"
                        className="frame-wipe object-cover"
                      />
                    )}
                    <span className="timecode absolute bottom-1 left-1.5 text-2xs text-faint">
                      {number}
                    </span>
                  </li>
                ))}
              </ol>

              <ol className="flex flex-col gap-1.5">
                {ideaText.lines.map((line, index) => (
                  <li
                    key={line}
                    className={`grid grid-cols-[1.5rem_minmax(0,1fr)] gap-2 text-sm leading-6 transition-opacity duration-300 motion-reduce:transition-none ${
                      index < linesShown ? "opacity-100" : "opacity-0"
                    }`}
                  >
                    <span className="timecode text-faint">{index + 1}</span>
                    <span className="text-foreground">{line}</span>
                  </li>
                ))}
              </ol>

              <div className="flex items-center gap-3">
                <span className="slate shrink-0 text-muted">{text.mockup.voice}</span>
                <Waveform isPlaying={progress === 9 && !isReducedMotion} isQuiet={progress < 9} />
              </div>

              {isDone && (
                <div className="flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
                  <p className="text-sm text-muted-strong">{text.demo.ending}</p>
                  <AccessCtaLink
                    isLanding
                    className={`${buttonClasses("primary", "md")} shrink-0 self-start sm:self-auto`}
                  >
                    <Icon name="arrowRight" />
                  </AccessCtaLink>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

/**
 * The big viewer: empty while the script is written, then the latest frame drawn, and from
 * "Animation" on, the idea's panorama panning.
 */
function MainView({
  idea,
  progress,
  framesShown,
}: {
  idea: Idea;
  progress: number;
  framesShown: number;
}) {
  const messages = useMessages();
  if (progress >= 10) {
    return (
      <div className="pan-strip pan-across absolute inset-y-0 left-0 w-[135%]">
        <Image
          src={panoramaUrl(idea)}
          alt=""
          fill
          sizes="(min-width: 1024px) 1000px, 135vw"
          loading="eager"
          className="object-cover"
        />
      </div>
    );
  }
  if (framesShown > 0) {
    const number = FRAME_NUMBERS[framesShown - 1];
    return (
      <Image
        key={`${idea}-${number}`}
        src={frameUrl(idea, number)}
        alt=""
        fill
        sizes="(min-width: 1024px) 720px, 100vw"
        loading="eager"
        className="frame-wipe object-cover"
      />
    );
  }
  return (
    <div className="absolute inset-0 flex items-center justify-center p-6 text-center">
      <p className={`${HEADLINE} text-lg text-media-foreground/80 sm:text-2xl`}>
        {messages.landing.ideas[idea].title}
      </p>
    </div>
  );
}
