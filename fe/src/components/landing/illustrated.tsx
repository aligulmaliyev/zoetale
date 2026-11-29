"use client";

import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";

export const STAGES = ["script", "storyboard", "voice", "animation", "render"] as const;

export type Stage = (typeof STAGES)[number];

/**
 * The label on every picture of the landing's ideas (and the sign-in card): "Made with
 * Zoetale", since they are storyboard frames of four real Zoetale projects
 * (`plans/brand/illustrations/REAL-PROJECTS.md`). It was "Illustrated preview" while they
 * were illustrations drawn for the site (M44).
 */
export function IllustratedLabel({ className = "" }: { className?: string }) {
  const messages = useMessages();
  return (
    <span
      className={`pointer-events-none z-10 rounded-pill bg-media/75 px-2 py-0.5 text-2xs font-medium text-media-foreground backdrop-blur-sm ${className}`}
    >
      {messages.landing.illustrated}
    </span>
  );
}

/** Bar heights (in % of the waveform's height), fixed so server and browser draw the same. */
const BARS = [
  34, 58, 42, 76, 50, 88, 62, 40, 70, 96, 64, 46, 80, 54, 36, 68, 92, 58, 44, 74, 52, 84, 60, 38,
  66, 48, 78, 56,
];

/** A voice's waveform; its bars move while `isPlaying` (never under reduced motion). */
export function Waveform({
  isPlaying,
  isQuiet = false,
  className = "",
}: {
  isPlaying: boolean;
  /** Not reached yet: drawn faint. */
  isQuiet?: boolean;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={`flex h-8 items-center gap-[3px] ${isQuiet ? "opacity-30" : ""} ${className}`}
    >
      {BARS.map((height, index) => (
        <span
          key={index}
          className={`w-[3px] flex-1 rounded-pill bg-info ${isPlaying ? "wave-bar" : ""}`}
          style={{ height: `${height}%`, animationDelay: `${(index % 7) * -0.13}s` }}
        />
      ))}
    </span>
  );
}

/**
 * Script → Storyboard → Voice → Animation → Render: the stages before `active` are done
 * (filled), the active one is lit (reel, generating), the rest wait (outline, muted). `active` past the last means all done.
 */
export function StageTrack({ active, className = "" }: { active: number; className?: string }) {
  const messages = useMessages();
  const text = messages.landing.stages;
  return (
    <ol aria-label={text.label} className={`flex items-center gap-1 sm:gap-2 ${className}`}>
      {STAGES.map((stage, index) => {
        const isDone = index < active;
        const isActive =
          index === active || (active >= STAGES.length && index === STAGES.length - 1);
        return (
          <li
            key={stage}
            className={`flex min-w-0 items-center gap-1 sm:flex-1 sm:gap-2 ${isActive ? "flex-[3]" : "flex-1"}`}
          >
            <span
              aria-current={index === active ? "step" : undefined}
              className={`flex min-h-control w-full min-w-0 items-center justify-center rounded-pill border px-1.5 text-2xs font-medium transition-colors duration-300 motion-reduce:transition-none sm:text-xs ${
                index === active
                  ? "border-info bg-info-surface text-info-strong"
                  : isDone
                    ? "border-border bg-surface-subtle text-foreground"
                    : "border-border text-muted"
              }`}
            >
              {/* Phones: the lit stage by name, the others by number. */}
              <span className={`truncate ${isActive ? "" : "sr-only sm:not-sr-only"}`}>
                {text[stage]}
              </span>
              {!isActive && (
                <span aria-hidden="true" className="timecode sm:hidden">
                  {index + 1}
                </span>
              )}
            </span>
            {index < STAGES.length - 1 && (
              <Icon name="chevronRight" className="size-3 shrink-0 text-faint" />
            )}
          </li>
        );
      })}
    </ol>
  );
}
