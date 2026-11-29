"use client";

import { useId, useState } from "react";

import { AmountText } from "@/components/credits";
import { QualityModeFields, type QualityValues } from "@/components/quality-mode-fields";
import { ErrorAlert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { PanelDialog } from "@/components/ui/panel-dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { useClipEstimate, useSetAutoClips } from "@/hooks/use-animation";
import { useUpdateQualityMode } from "@/hooks/use-project";
import { useMessages } from "@/i18n/locale-provider";
import type { ProjectRead } from "@/lib/api-client";

/**
 * M33: a narration project's quality mode. M36: a small status chip ("Quality mode: on") under
 * the scene list that opens the project's settings dialog, where it is changed. Episodes take
 * it from their series. A change applies to generations started afterwards.
 */
export function ProjectQualitySettings({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const text = messages.qualityMode;
  const [isOpen, setIsOpen] = useState(false);
  if (project.format !== "narration") {
    return null;
  }
  const isOn = project.quality_mode === "on";
  return (
    <>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => setIsOpen(true)}
        aria-haspopup="dialog"
        className="self-start rounded-pill"
      >
        <Icon name="sliders" className="size-3.5" />
        {isOn ? text.summaryOn : text.summaryOff}
      </Button>
      {isOpen && <ProjectSettingsDialog project={project} onClose={() => setIsOpen(false)} />}
    </>
  );
}

/** M36: a narration project's settings that change after it was created: quality mode and
 * two image candidates. */
export function ProjectSettingsDialog({
  project,
  onClose,
}: {
  project: ProjectRead;
  onClose: () => void;
}) {
  const messages = useMessages();
  const update = useUpdateQualityMode(project.id);
  const values: QualityValues = {
    qualityMode: project.quality_mode,
    imageCandidates: project.image_candidates === 2 ? 2 : 1,
  };
  return (
    <PanelDialog
      title={messages.projectSettings.title}
      intro={messages.projectSettings.intro}
      onClose={onClose}
      widthClassName="max-w-lg"
    >
      <QualityModeFields
        values={values}
        isDisabled={update.isPending}
        onChange={(key, value) =>
          update.mutate(
            key === "qualityMode"
              ? {
                  quality_mode: value as QualityValues["qualityMode"],
                  // Two candidates need quality mode: switching it off turns them off too.
                  ...(value === "off" ? { image_candidates: 1 as const } : {}),
                }
              : { image_candidates: value as QualityValues["imageCandidates"] },
          )
        }
      />
      {update.error && <ErrorAlert error={update.error} />}
    </PanelDialog>
  );
}

/**
 * M36, narration: start each scene's clip as soon as its image and voice are approved.
 * Switching it on shows (and sends) the estimate of every clip still missing, the most the
 * automatic clips may spend. Episodes follow their series (a read-only chip).
 */
export function ProjectAutoClips({ project }: { project: ProjectRead }) {
  const messages = useMessages();
  const text = messages.autoClips;
  const update = useSetAutoClips(project.id);
  const missing = useClipEstimate(project.id, "missing", project.format === "narration");
  const [isConfirming, setIsConfirming] = useState(false);
  const checkboxId = useId();
  if (project.format !== "narration") {
    return project.auto_start_clips ? (
      <span className="w-fit rounded-pill bg-surface px-2 py-0.5 text-xs text-muted-strong">
        {text.chip}
      </span>
    ) : null;
  }
  const total = missing.data?.total_usd ?? null;
  const remaining = project.auto_clips_remaining_usd;
  return (
    <div className="flex flex-col gap-1 text-sm">
      <div className="flex items-start gap-2">
        <input
          id={checkboxId}
          type="checkbox"
          className="mt-0.5"
          checked={project.auto_start_clips}
          disabled={update.isPending || (!project.auto_start_clips && total === null)}
          onChange={(event) => {
            if (event.target.checked) {
              setIsConfirming(true);
            } else {
              update.mutate({ isEnabled: false, expectedCostUsd: null });
            }
          }}
        />
        <label htmlFor={checkboxId} className="flex flex-col">
          <span>{text.label}</span>
          <span className="text-xs text-muted">
            {project.auto_start_clips && remaining !== null ? (
              <AmountText usd={remaining}>{(amount) => text.left(amount)}</AmountText>
            ) : (
              text.hint
            )}
          </span>
        </label>
      </div>
      {update.error && <ErrorAlert error={update.error} />}
      <ConfirmDialog
        isOpen={isConfirming && total !== null}
        title={text.confirmTitle}
        confirmLabel={text.confirm}
        isConfirming={update.isPending}
        onConfirm={() =>
          update.mutate(
            { isEnabled: true, expectedCostUsd: total },
            { onSettled: () => setIsConfirming(false) },
          )
        }
        onCancel={() => setIsConfirming(false)}
      >
        <p>
          <AmountText usd={total ?? 0}>{(amount) => text.confirmBody(amount)}</AmountText>
        </p>
      </ConfirmDialog>
    </div>
  );
}
