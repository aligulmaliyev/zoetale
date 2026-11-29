"use client";

import { useId, useRef } from "react";

import { Button } from "@/components/ui/button";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages/en";
import type { PipelineStage } from "@/components/stage-stepper";

type ShortcutRow = [string[], string];

/** The keys of one stage page. Card pages share J/K/A; a workspace (a stage on wide screens)
 * adds what its stage has: R (rewrite, or a regeneration that always asks first) and Space. */
export function stageShortcuts(
  stage: PipelineStage | null,
  isWorkspace: boolean,
  isEpisode: boolean,
  messages: Messages,
): { rows: ShortcutRow[]; footnote: string } {
  const text = messages.shortcuts;
  const moves: ShortcutRow[] = [
    [["J"], text.nextScene],
    [["K"], text.previousScene],
  ];
  const tail: ShortcutRow[] = [
    [["?"], text.help],
    [["Esc"], text.close],
  ];
  if (!isWorkspace) {
    return {
      rows: [...moves, [["A"], text.approve], ...tail],
      footnote: text.noPaidShortcuts,
    };
  }
  const approve: ShortcutRow = [["A"], text.approveSelected];
  switch (stage) {
    case "script":
      return {
        rows: [...moves, approve, [["R"], text.rewrite], ...tail],
        footnote: text.rewriteFree,
      };
    case "storyboard":
      return {
        rows: [...moves, approve, [["R"], text.regenerateImage], ...tail],
        footnote: text.regenerateAsks,
      };
    case "voiceover":
      return isEpisode
        ? {
            rows: [...moves, [["A"], text.approveScene], [["Space"], text.playAudio], ...tail],
            footnote: text.noPaidShortcuts,
          }
        : {
            rows: [
              ...moves,
              approve,
              [["R"], text.regenerateAudio],
              [["Space"], text.playAudio],
              ...tail,
            ],
            footnote: text.regenerateAsks,
          };
    case "render":
      return {
        rows: [...moves, [["Space"], text.playPreview], ...tail],
        footnote: text.noPaidShortcuts,
      };
    default:
      return {
        rows: [...moves, approve, [["R"], text.regenerate], [["Space"], text.playPause], ...tail],
        footnote: text.paidAsks,
      };
  }
}

/** The review shortcuts of a stage page (opened with "?" or the keyboard button). */
export function ShortcutsDialog({
  isOpen,
  stage = null,
  isWorkspace = false,
  isEpisode = false,
  onClose,
}: {
  isOpen: boolean;
  stage?: PipelineStage | null;
  isWorkspace?: boolean;
  isEpisode?: boolean;
  onClose: () => void;
}) {
  const messages = useMessages();
  const text = messages.shortcuts;
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  useModalFocus({ isOpen, containerRef: dialogRef, initialFocusRef: closeRef, onEscape: onClose });

  if (!isOpen) {
    return null;
  }
  const { rows, footnote } = stageShortcuts(stage, isWorkspace, isEpisode, messages);
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-4 sm:items-center">
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-overlay/60 backdrop-blur-sm"
        onClick={onClose}
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative w-full max-w-md rounded-card border border-border-strong/60 bg-surface p-6 shadow-high motion-safe:animate-rise"
      >
        <h2 id={titleId} className="font-display text-lg font-semibold tracking-tight">
          {text.title}
        </h2>
        <p className="mt-1 text-sm text-muted-strong">{text.intro}</p>
        <dl className="mt-5 flex flex-col divide-y divide-border">
          {rows.map(([keys, label]) => (
            <div key={label} className="flex items-center justify-between gap-4 py-3">
              <dt className="text-sm">{label}</dt>
              <dd className="flex gap-1">
                {keys.map((key) => (
                  <kbd
                    key={key}
                    className="timecode min-w-7 rounded-[4px] border border-border-strong bg-surface-subtle px-2 py-0.5 text-center text-xs shadow-low"
                  >
                    {key}
                  </kbd>
                ))}
              </dd>
            </div>
          ))}
        </dl>
        <p className="mt-4 text-xs text-muted">{footnote}</p>
        <div className="mt-5 flex justify-end">
          <Button ref={closeRef} onClick={onClose}>
            {text.close}
          </Button>
        </div>
      </div>
    </div>
  );
}
