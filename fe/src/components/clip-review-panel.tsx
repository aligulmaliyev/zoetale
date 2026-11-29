"use client";

import { Price } from "@/components/credits";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { MediaImage } from "@/components/ui/media-image";
import { useCleanPart, useSetEndFrame } from "@/hooks/use-animation";
import { useScenePrices } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { SceneRead, VideoClipAssetRead } from "@/lib/api-client";
import { needsCloserFraming } from "@/lib/video";

/**
 * M33: what the automatic check of a generated clip found, each issue with the frame it is
 * seen in, while the clip waits for review. The check never makes a clip again; "Fix the
 * motion prompt" writes the prompt again to avoid the issues (the user regenerates after).
 */
export function ClipReviewPanel({
  clip,
  onFixPrompt,
  isFixing = false,
  isFixDisabled = false,
  intruderChoices,
}: {
  clip: VideoClipAssetRead | null;
  onFixPrompt?: () => void;
  isFixing?: boolean;
  isFixDisabled?: boolean;
  /** M37: what the card can do about someone walking in (absent: the choices are not shown). */
  intruderChoices?: Omit<IntruderChoicesProps, "clip">;
}) {
  const messages = useMessages();
  const text = messages.clipReview;
  if (clip === null || clip.status !== "pending_approval") {
    return null;
  }
  if (clip.review_skipped) {
    return <p className="text-xs text-muted">{text.skipped}</p>;
  }
  const issues = clip.review?.issues ?? [];
  if (issues.length === 0) {
    return null;
  }
  return (
    <Alert tone="warning" title={text.title}>
      <ul className="flex flex-col gap-2">
        {issues.map((issue) => {
          const seconds = issue.seconds.toFixed(1);
          return (
            <li key={`${issue.code}-${issue.frame_url}`} className="flex items-start gap-3">
              <MediaImage
                fileUrl={issue.frame_url}
                alt={text.frameAlt(seconds)}
                sizes="96px"
                className="w-24 shrink-0 rounded-control bg-media object-cover"
              />
              <p className="min-w-0 text-xs break-words">
                <span className="font-medium">{text.codes[issue.code]}</span>{" "}
                <span className={issue.severity === "major" ? "text-danger" : "text-muted"}>
                  ({messages.image.severity[issue.severity]})
                </span>{" "}
                <span className="timecode text-muted">{text.at(seconds)}</span>
                <br />
                {issue.detail}
              </p>
            </li>
          );
        })}
      </ul>
      {needsCloserFraming(clip) && <p className="mt-2 text-xs">{text.reframe}</p>}
      {clip.review?.intruder_seconds != null && intruderChoices && (
        <IntruderChoices clip={clip} {...intruderChoices} />
      )}
      <p className="mt-2 text-xs">{text.hint}</p>
      {onFixPrompt && (
        <div className="mt-2 flex justify-end">
          <Button size="sm" onClick={onFixPrompt} isLoading={isFixing} disabled={isFixDisabled}>
            {isFixing ? text.fixing : text.fix}
          </Button>
        </div>
      )}
    </Alert>
  );
}

interface IntruderChoicesProps {
  clip: VideoClipAssetRead;
  scene: SceneRead;
  /** The price of a new clip of this scene; null while it loads. */
  regenerateCostUsd: number | null;
  onRegenerate: () => void;
  onCamera?: () => void;
  isDisabled: boolean;
}

/**
 * M37: someone walks into the clip. The choices, each with its price: keep the part before
 * them (free, when it covers the scene), regenerate with a new seed, a camera move (free),
 * and end on a clean frame (an end frame, one image).
 */
function IntruderChoices({
  clip,
  scene,
  regenerateCostUsd,
  onRegenerate,
  onCamera,
  isDisabled,
}: IntruderChoicesProps) {
  const messages = useMessages();
  const text = messages.clipReview.intruder;
  const free = messages.clipSource.free;
  const cleanPart = useCleanPart(scene.project_id);
  const setEndFrame = useSetEndFrame(scene.project_id);
  const prices = useScenePrices(scene.project_id, scene.id);
  const review = clip.review;
  if (!review || review.intruder_seconds == null) {
    return null;
  }
  const isBusy = isDisabled || cleanPart.isPending || setEndFrame.isPending;
  const isFallback = review.fallback === "camera";
  const canEndFrame = scene.clip_source === "ai" && scene.end_frame !== "on" && !isFallback;
  const endFramePrice = prices?.end_frame_usd ?? null;
  const price = (usd: number | null) =>
    usd === null ? "" : usd === 0 ? free : <Price usd={usd} variant="mono" />;
  return (
    <div className="mt-3 flex flex-col gap-2 border-t border-line pt-3">
      <p className="text-xs font-medium">{text.title(review.intruder_seconds.toFixed(1))}</p>
      {review.auto_repair_skipped && (
        <p className="text-xs text-muted">{text.repairSkipped[review.auto_repair_skipped]}</p>
      )}
      {isFallback && <p className="text-xs">{text.fallback}</p>}
      <p className="text-xs text-muted">{text.body}</p>
      <div className="flex flex-wrap gap-2">
        {review.can_use_clean_part && review.clean_ms != null && (
          <Button
            size="sm"
            variant="primary"
            title={text.cleanPartHint((review.clean_ms / 1000).toFixed(1))}
            isLoading={cleanPart.isPending}
            disabled={isBusy}
            onClick={() => cleanPart.mutate({ sceneId: scene.id, clipId: clip.id })}
          >
            {text.cleanPart} · {free}
          </Button>
        )}
        {onCamera && (
          <Button
            size="sm"
            variant={isFallback ? "primary" : "secondary"}
            title={text.cameraHint}
            disabled={isBusy}
            onClick={onCamera}
          >
            {text.camera} · {free}
          </Button>
        )}
        {!isFallback && (
          <Button size="sm" variant="secondary" disabled={isBusy} onClick={onRegenerate}>
            {text.regenerate}
            {regenerateCostUsd !== null && <> · {price(regenerateCostUsd)}</>}
          </Button>
        )}
        {canEndFrame && (
          <Button
            size="sm"
            variant="secondary"
            title={text.endFrameHint}
            isLoading={setEndFrame.isPending}
            disabled={isBusy}
            onClick={() => setEndFrame.mutate({ sceneId: scene.id, endFrame: "on" })}
          >
            {text.endFrame}
            {endFramePrice !== null && <> · {price(endFramePrice)}</>}
          </Button>
        )}
      </div>
    </div>
  );
}
