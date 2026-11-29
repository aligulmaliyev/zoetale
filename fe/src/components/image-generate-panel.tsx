"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Spinner } from "@/components/ui/spinner";
import { useMessages } from "@/i18n/locale-provider";
import type { ReferenceFlowState } from "@/lib/storyboard";

interface ImageGeneratePanelProps {
  state: ReferenceFlowState;
  canSkipReference: boolean;
  /** A generate request is in flight. */
  isStarting: boolean;
  isDisabled: boolean;
  onGenerate: (options: { skipReference: boolean }) => void;
  /** Start the remaining scenes right after scene 1 is approved (the viewer's choice). */
  autoContinue: boolean;
  onAutoContinueChange: (value: boolean) => void;
  /** In a workspace's narrow scene-list column: less padding, smaller text. */
  isCompact?: boolean;
  /** M33: every image is drawn twice (quality mode with two candidates). */
  hasTwoCandidates?: boolean;
}

/**
 * The two-step "Generate images" flow (§8): scene 1 first, then, once it is approved, the
 * rest with scene 1 as the character reference. Skipping the reference queues all at once.
 */
export function ImageGeneratePanel({
  state,
  canSkipReference,
  isStarting,
  isDisabled,
  onGenerate,
  autoContinue,
  onAutoContinueChange,
  isCompact = false,
  hasTwoCandidates = false,
}: ImageGeneratePanelProps) {
  const messages = useMessages();
  const text = messages.storyboard.generate;
  const [isConfirmingSkip, setIsConfirmingSkip] = useState(false);
  const label = (value: string) =>
    hasTwoCandidates ? messages.storyboard.twoCandidates(value) : value;

  if (state.kind === "no_scenes" || state.kind === "all_queued") {
    return null;
  }

  let title: string;
  let body: string;
  let action: { label: string; isEnabled: boolean } | null = null;
  switch (state.kind) {
    case "needs_reference":
      title = text.needsReferenceTitle;
      body = text.needsReferenceBody;
      action = { label: text.needsReferenceButton, isEnabled: true };
      break;
    case "reference_generating":
      title = text.referenceGeneratingTitle;
      body = text.referenceGeneratingBody;
      break;
    case "reference_pending":
      title = text.referencePendingTitle;
      body = text.referencePendingBody;
      break;
    case "ready_for_rest":
      title = text.readyTitle;
      body = text.readyBody;
      action = { label: text.readyButton(state.remainingCount), isEnabled: true };
      break;
  }

  return (
    <Card className={`flex flex-col gap-3 ${isCompact ? "p-3" : "p-4 sm:p-5"}`}>
      <section aria-label={title} className="flex flex-col gap-3">
        <div>
          <h3
            className={`flex items-center gap-2 font-semibold ${isCompact ? "text-sm" : "text-base"}`}
          >
            {state.kind === "reference_generating" && <Spinner />}
            {title}
          </h3>
          <p className={`mt-1 text-muted-strong ${isCompact ? "text-xs" : "text-sm"}`}>{body}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {action && (
            <Button
              variant="primary"
              onClick={() => onGenerate({ skipReference: false })}
              isLoading={isStarting}
              disabled={isDisabled || !action.isEnabled}
            >
              {isStarting ? messages.common.starting : label(action.label)}
            </Button>
          )}
          {canSkipReference && (
            <Button
              variant="ghost"
              onClick={() => setIsConfirmingSkip(true)}
              disabled={isDisabled || isStarting}
            >
              {label(text.skipButton)}
            </Button>
          )}
        </div>
        {canSkipReference && <p className="text-xs text-muted">{text.skipHint}</p>}
        {state.kind !== "ready_for_rest" && (
          <label className="flex items-center gap-2 text-sm text-muted-strong">
            <input
              type="checkbox"
              checked={autoContinue}
              onChange={(event) => onAutoContinueChange(event.target.checked)}
              className="size-4 accent-accent"
            />
            {text.autoContinue}
          </label>
        )}
      </section>

      <ConfirmDialog
        isOpen={isConfirmingSkip}
        title={text.skipTitle}
        confirmLabel={text.skipConfirm}
        confirmVariant="primary"
        onConfirm={() => {
          setIsConfirmingSkip(false);
          onGenerate({ skipReference: true });
        }}
        onCancel={() => setIsConfirmingSkip(false)}
      >
        {text.skipBody}
      </ConfirmDialog>
    </Card>
  );
}
