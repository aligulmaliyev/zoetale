"use client";

import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { useMessages } from "@/i18n/locale-provider";
import type { SceneRead } from "@/lib/api-client";
import { analyzeDuration, analyzeScript } from "@/lib/script-assistant";
import { formatDuration } from "@/lib/voiceover";

export function ScriptAssistant({
  scenes,
  isEpisode,
  targetSeconds = null,
}: {
  scenes: SceneRead[];
  isEpisode: boolean;
  /** The length the script is written for; null when unknown here. */
  targetSeconds?: number | null;
}) {
  const messages = useMessages();
  const guidance = analyzeScript(scenes, isEpisode);
  const duration = analyzeDuration(scenes, isEpisode);
  const targetMs = targetSeconds === null ? null : targetSeconds * 1000;
  const fill = targetMs ? Math.min(100, Math.round((duration.totalMs / targetMs) * 100)) : 0;
  const isNearTarget = targetMs !== null && Math.abs(duration.totalMs - targetMs) <= targetMs * 0.2;
  const checks = [
    {
      passed: guidance.missingContent.length === 0,
      ready: messages.scriptAssistant.contentReady,
      needsAttention: messages.scriptAssistant.contentMissing(guidance.missingContent.length),
    },
    {
      passed: guidance.missingVisuals.length === 0,
      ready: messages.scriptAssistant.visualReady,
      needsAttention: messages.scriptAssistant.visualMissing(guidance.missingVisuals.length),
    },
    {
      passed: guidance.pendingApproval.length === 0,
      ready: messages.scriptAssistant.approvalReady,
      needsAttention: messages.scriptAssistant.approvalPending(guidance.pendingApproval.length),
    },
  ];
  const focusIndexes = [
    ...new Set([
      ...guidance.missingContent,
      ...guidance.missingVisuals,
      ...guidance.pendingApproval,
    ]),
  ].sort((a, b) => a - b);

  return (
    <Card className="flex flex-col gap-4 p-4 sm:p-5">
      <header>
        <h2 className="text-base font-semibold">{messages.scriptAssistant.title}</h2>
        <p className="mt-1 text-sm text-muted-strong">{messages.scriptAssistant.intro}</p>
      </header>

      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-medium">{messages.scriptAssistant.checklistTitle}</h3>
        <ul className="grid gap-2 sm:grid-cols-3">
          {checks.map((check) => (
            <li
              key={check.ready}
              className="flex min-w-0 items-start justify-between gap-3 rounded-control bg-surface p-3"
            >
              <span className="text-sm text-foreground">
                {check.passed ? check.ready : check.needsAttention}
              </span>
              <Badge tone={check.passed ? "success" : "warning"}>
                {check.passed
                  ? messages.scriptAssistant.ready
                  : messages.scriptAssistant.needsAttention}
              </Badge>
            </li>
          ))}
        </ul>
      </div>

      {focusIndexes.length > 0 && (
        <div className="flex flex-col gap-2 border-t border-border pt-3">
          <h3 className="text-sm font-medium">{messages.scriptAssistant.focusTitle}</h3>
          <ul className="flex flex-wrap gap-x-4 gap-y-2">
            {focusIndexes.map((index) => (
              <li key={scenes[index].id}>
                <a
                  href={`#script-scene-${scenes[index].id}`}
                  className="rounded-control text-sm font-medium text-accent-strong underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                >
                  {messages.scriptAssistant.reviewScene(index + 1)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-col gap-3 border-t border-border pt-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h3 className="text-sm font-medium">{messages.scriptAssistant.lengthTitle}</h3>
            <p className="text-xs text-muted">{messages.scriptAssistant.lengthHint}</p>
          </div>
          <p className="timecode text-sm">
            <span className="font-semibold">{formatDuration(duration.totalMs)}</span>
            {targetMs !== null && (
              <span className="text-muted">
                {" · "}
                {messages.scriptAssistant.target(formatDuration(targetMs))}
              </span>
            )}
          </p>
        </div>
        {targetMs !== null && (
          <span aria-hidden="true" className="h-1.5 w-full overflow-hidden rounded-pill bg-border">
            <span
              className={`block h-full rounded-pill ${isNearTarget ? "bg-success" : "bg-accent"}`}
              style={{ width: `${fill}%` }}
            />
          </span>
        )}
        <ol className="flex flex-wrap gap-2">
          {duration.sceneMs.map((value, index) => {
            const isLong = duration.longScenes.includes(index);
            return (
              <li
                key={scenes[index].id}
                aria-label={messages.scriptAssistant.sceneLength(index + 1, formatDuration(value))}
                className={`timecode rounded-[4px] px-2 py-0.5 text-[0.6875rem] ${
                  isLong
                    ? "bg-accent-surface text-accent-strong"
                    : "bg-surface-subtle text-muted-strong"
                }`}
              >
                {String(index + 1).padStart(2, "0")} · {formatDuration(value)}
              </li>
            );
          })}
        </ol>
        {duration.longScenes.map((index) => (
          <p key={scenes[index].id} className="text-xs text-accent-strong">
            {messages.scriptAssistant.longScene(index + 1, formatDuration(duration.sceneMs[index]))}
          </p>
        ))}
      </div>

      <p className="text-xs text-muted">{messages.scriptAssistant.tip}</p>
    </Card>
  );
}
