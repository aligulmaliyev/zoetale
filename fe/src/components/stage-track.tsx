"use client";

import { PIPELINE_STAGES } from "@/components/stage-stepper";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectStage } from "@/lib/api-client";

/** Five segments, one per stage: green when done, amber where the project waits, dim ahead. */
export function StageTrack({ stage, className = "" }: { stage: ProjectStage; className?: string }) {
  const messages = useMessages();
  const currentIndex =
    stage === "completed" ? PIPELINE_STAGES.length : PIPELINE_STAGES.indexOf(stage);
  return (
    <div
      role="img"
      aria-label={messages.stage[stage]}
      className={`grid grid-cols-5 gap-1 ${className}`}
    >
      {PIPELINE_STAGES.map((item, index) => (
        <span
          key={item}
          className={`h-1 rounded-pill ${
            index < currentIndex ? "bg-success" : index === currentIndex ? "bg-accent" : "bg-border"
          }`}
        />
      ))}
    </div>
  );
}
