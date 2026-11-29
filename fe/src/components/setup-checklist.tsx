"use client";

import Link from "next/link";

import { FOCUS_RING } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { SeriesRead } from "@/lib/api-client";
import { canJoinCast } from "@/lib/characters";
import { routes } from "@/lib/routes";

type SetupStep = "settings" | "characters" | "episodes";

interface StepState {
  step: SetupStep;
  isDone: boolean;
  description: string;
}

/** Which setup steps of a new series are done (pure; the order is the order to do them). */
export function setupSteps(
  series: Pick<SeriesRead, "style_prompt" | "style_images" | "characters">,
  episodeCount: number,
  messages: Messages,
): StepState[] {
  const text = messages.setup;
  const hasLook = series.style_prompt.trim() !== "" || series.style_images.length > 0;
  const readyCount = series.characters.filter(canJoinCast).length;
  return [
    {
      step: "settings",
      isDone: hasLook,
      description: hasLook ? text.settingsDone : text.settingsTodo,
    },
    {
      step: "characters",
      // Optional: an episode may have no cast (the narrator speaks).
      isDone: readyCount > 0 || episodeCount > 0,
      description: readyCount > 0 ? text.charactersDone(readyCount) : text.charactersTodo,
    },
    {
      step: "episodes",
      isDone: episodeCount > 0,
      description: episodeCount > 0 ? text.episodesDone(episodeCount) : text.episodesTodo,
    },
  ];
}

interface SetupChecklistProps {
  seriesId: string;
  steps: StepState[];
}

/** "1. Settings → 2. Characters → 3. Episodes", each marked done or to do. */
export function SetupChecklist({ seriesId, steps }: SetupChecklistProps) {
  const messages = useMessages();
  const nextStep = steps.find((step) => !step.isDone)?.step ?? null;
  return (
    <Card className="p-4 sm:p-5">
      <h2 className="text-base font-semibold">{messages.setup.title}</h2>
      <ol aria-label={messages.setup.label} className="mt-3 grid gap-3 sm:grid-cols-3">
        {steps.map(({ step, isDone, description }, index) => {
          const isNext = step === nextStep;
          return (
            <li key={step} className="relative flex">
              <Link
                href={routes.series(seriesId).tab(step)}
                aria-label={messages.setup.open(messages.setup.steps[step])}
                className={`flex flex-1 items-start gap-3 rounded-control border border-border p-3 transition-colors ${FOCUS_RING} ${
                  isNext
                    ? "border-border-strong bg-surface-subtle hover:bg-surface-subtle"
                    : "border-border hover:bg-surface-subtle"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`flex size-7 shrink-0 items-center justify-center rounded-pill text-xs font-semibold ${
                    isDone
                      ? "bg-success text-primary-foreground"
                      : isNext
                        ? "border-2 border-focus text-foreground"
                        : "border border-border text-muted"
                  }`}
                >
                  {isDone ? "✓" : index + 1}
                </span>
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="text-sm font-medium">
                    {index + 1}. {messages.setup.steps[step]}
                    <span className="sr-only">
                      {" "}
                      ({isDone ? messages.setup.done : messages.setup.todo})
                    </span>
                  </span>
                  <span className="text-xs text-muted-strong">{description}</span>
                </span>
              </Link>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

export function isSetupComplete(steps: StepState[]): boolean {
  return steps.every((step) => step.isDone);
}
