"use client";

import { Badge } from "@/components/ui/badge";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead } from "@/lib/api-client";
import { readinessIssues } from "@/lib/characters";

/** "Ready" or "Not ready" (the reasons are in the title and read by screen readers). */
export function ReadyBadge({
  character,
}: {
  character: Pick<CharacterRead, "is_ready" | "designs" | "is_voice_valid">;
}) {
  const messages = useMessages();
  if (character.is_ready) {
    return (
      <Badge tone="success">
        <svg aria-hidden="true" viewBox="0 0 20 20" className="size-3.5" fill="currentColor">
          <path
            fillRule="evenodd"
            d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.58l7.3-7.3a1 1 0 0 1 1.4 0Z"
            clipRule="evenodd"
          />
        </svg>
        {messages.character.ready}
      </Badge>
    );
  }
  const issues = readinessIssues(character, messages);
  return (
    <span title={issues.join(" · ")}>
      <Badge tone="warning">
        {messages.character.notReady}
        <span className="sr-only">: {issues.join(", ")}</span>
      </Badge>
    </span>
  );
}

/** The reasons as a short list, for cards and the cast picker. */
export function ReadinessIssues({
  character,
  className = "",
}: {
  character: Pick<CharacterRead, "designs" | "is_voice_valid">;
  className?: string;
}) {
  const messages = useMessages();
  const issues = readinessIssues(character, messages);
  if (issues.length === 0) {
    return null;
  }
  return (
    <ul className={`flex flex-col gap-0.5 text-xs text-accent-strong ${className}`}>
      {issues.map((issue) => (
        <li key={issue} className="flex items-start gap-2">
          <span aria-hidden="true" className="mt-2 size-1 shrink-0 rounded-pill bg-current" />
          {issue}
        </li>
      ))}
    </ul>
  );
}
