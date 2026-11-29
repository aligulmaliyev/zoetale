"use client";

import { Badge } from "@/components/ui/badge";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectStage } from "@/lib/api-client";

export function StageBadge({ stage }: { stage: ProjectStage }) {
  const messages = useMessages();
  if (stage === "completed") {
    return (
      <Badge tone="success">
        <svg aria-hidden="true" viewBox="0 0 20 20" className="size-3.5" fill="currentColor">
          <path
            fillRule="evenodd"
            d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.58l7.3-7.3a1 1 0 0 1 1.4 0Z"
            clipRule="evenodd"
          />
        </svg>
        {messages.stage.completed}
      </Badge>
    );
  }
  return <Badge tone="accent">{messages.stage[stage]}</Badge>;
}
