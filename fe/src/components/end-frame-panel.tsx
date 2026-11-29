"use client";

import { useId, useState } from "react";

import { PricedLabel } from "@/components/credits";
import { ReuseVersionButton } from "@/components/reuse-version-button";
import { ASPECT_LAYOUTS, type AspectRatio } from "@/components/scene-image-card";
import { TEXTAREA_CLASSES } from "@/components/scene-script-editor";
import { StatusBadge } from "@/components/status-badge";
import { Alert, ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { InfoTip } from "@/components/ui/info-tip";
import { MediaImage } from "@/components/ui/media-image";
import { Spinner } from "@/components/ui/spinner";
import { useApproveEndFrame, useGenerateEndFrame, useSetEndFrame } from "@/hooks/use-animation";
import { useScenePrices } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { SceneClipEstimateRead, SceneRead } from "@/lib/api-client";

/**
 * M33: an AI clip may end on an end frame, an edit of the approved image showing the
 * scene's end state. Switch it on, write (or have the motion prompt writer write) the end
 * state, make the end frame at the image price, and approve it; the clip waits for that.
 */
export function EndFramePanel({
  scene,
  sceneNumber,
  estimate,
  aspectRatio,
  isLocked,
}: {
  scene: SceneRead;
  sceneNumber: number;
  estimate: SceneClipEstimateRead | null;
  aspectRatio: AspectRatio;
  isLocked: boolean;
}) {
  const messages = useMessages();
  const text = messages.endFrame;
  const projectId = scene.project_id;
  const prices = useScenePrices(projectId, scene.id);
  const setEndFrame = useSetEndFrame(projectId);
  const generate = useGenerateEndFrame(projectId);
  const approve = useApproveEndFrame(projectId);
  const [draft, setDraft] = useState<string | null>(null);
  const toggleId = useId();
  const stateId = useId();

  if (scene.clip_source !== "ai") {
    return null;
  }
  const isOn = scene.end_frame === "on";
  const endFrame = scene.current_end_frame ?? null;
  const status = endFrame?.status ?? null;
  const isClipGenerating = scene.current_clip?.status === "generating";
  const isBusy = isLocked || isClipGenerating || setEndFrame.isPending;
  const endState = draft ?? scene.end_state;
  const isDirty = draft !== null && draft.trim() !== scene.end_state;
  const cost = estimate?.end_frame_cost_usd ?? null;
  // M36: the price of one end frame (0 with a free image engine: no price shown).
  const priceUsd = prices?.end_frame_usd ?? cost;
  const canMake =
    !isBusy &&
    !isDirty &&
    scene.current_image?.status === "approved" &&
    scene.end_state.trim() !== "" &&
    status !== "generating" &&
    cost !== null;
  const review = endFrame?.review ?? null;
  const issues = status === "pending_approval" ? (review?.issues ?? []) : [];

  function saveEndState() {
    if (draft === null) {
      return;
    }
    if (!isDirty) {
      setDraft(null);
      return;
    }
    setEndFrame.mutate(
      { sceneId: scene.id, endState: draft.trim() },
      { onSuccess: () => setDraft(null) },
    );
  }

  return (
    <section className="flex flex-col gap-2 rounded-control border border-border p-3">
      <div className="flex items-center gap-1">
        <label htmlFor={toggleId} className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            id={toggleId}
            type="checkbox"
            checked={isOn}
            disabled={isBusy}
            onChange={(event) =>
              setEndFrame.mutate({
                sceneId: scene.id,
                endFrame: event.target.checked ? "on" : "off",
              })
            }
            className="size-4 shrink-0 accent-foreground"
          />
          <span className="font-medium">{text.toggle}</span>
        </label>
        <InfoTip text={text.hint} />
      </div>

      {isOn && (
        <>
          <div className="flex items-center gap-1">
            <label htmlFor={stateId} className="text-sm font-medium">
              {text.endState}
            </label>
            <InfoTip text={text.endStateHint} />
          </div>
          <textarea
            id={stateId}
            value={endState}
            placeholder={text.endStatePlaceholder}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={saveEndState}
            disabled={isBusy}
            rows={2}
            maxLength={300}
            className={`${TEXTAREA_CLASSES} min-h-14`}
          />

          <div className="flex flex-wrap items-start gap-3">
            {endFrame?.file_url && status !== "generating" && (
              <div
                className={`w-40 overflow-hidden rounded-control bg-media ${ASPECT_LAYOUTS[aspectRatio].frameClassName}`}
              >
                <MediaImage
                  fileUrl={endFrame.file_url}
                  alt={text.imageAlt(sceneNumber)}
                  sizes="160px"
                  isThumbnail
                  className="size-full object-contain"
                />
              </div>
            )}
            <div className="flex flex-col gap-2">
              {status && <StatusBadge status={status} />}
              {status === "generating" && (
                <p role="status" className="flex items-center gap-2 text-xs text-muted">
                  <Spinner /> {text.making}
                </p>
              )}
              {status === "failed" && endFrame?.error_message && (
                <p className="text-xs text-danger">{endFrame.error_message}</p>
              )}
              {status === "draft" && endFrame?.file_url && (
                <p className="text-xs text-accent-strong">{text.stale}</p>
              )}
            </div>
          </div>

          {issues.length > 0 && (
            <Alert tone="warning" title={messages.image.reviewTitle}>
              <ul className="list-disc space-y-1 pl-4">
                {issues.map((issue, index) => (
                  <li key={`${issue.code}-${index}`}>
                    <span className="font-medium">{messages.image.issueCodes[issue.code]}</span>:{" "}
                    {issue.detail}
                  </li>
                ))}
              </ul>
            </Alert>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {status === "draft" && endFrame?.file_url && !isBusy && (
              <ReuseVersionButton
                projectId={projectId}
                target={{ kind: "end_frame", sceneId: scene.id }}
              />
            )}
            {cost !== null && status !== "generating" && (
              <Button
                size="sm"
                variant={endFrame ? "ghost" : "secondary"}
                onClick={() => generate.mutate(scene.id)}
                isLoading={generate.isPending}
                disabled={!canMake || generate.isPending}
              >
                {<PricedLabel label={endFrame ? text.remake : text.make} usd={priceUsd} />}
              </Button>
            )}
            {status === "pending_approval" && (
              <Button
                size="sm"
                variant="primary"
                onClick={() => approve.mutate(scene.id)}
                isLoading={approve.isPending}
                disabled={isBusy || approve.isPending}
              >
                {text.approve}
              </Button>
            )}
          </div>
        </>
      )}

      {[setEndFrame.error, generate.error, approve.error].map(
        (error, index) => error && <ErrorAlert key={index} error={error} />,
      )}
    </section>
  );
}
