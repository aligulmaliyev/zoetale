"use client";

import { useId, useRef, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";

/**
 * M36: a modal panel of settings (the narrator, a project's settings): a title, a close
 * button, and its content scrolling inside. Escape or the backdrop closes it. Mounted only
 * while open.
 */
export function PanelDialog({
  title,
  intro,
  onClose,
  widthClassName = "max-w-2xl",
  children,
}: {
  title: string;
  intro?: string;
  onClose: () => void;
  widthClassName?: string;
  children: ReactNode;
}) {
  const messages = useMessages();
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  useModalFocus({
    isOpen: true,
    containerRef: dialogRef,
    initialFocusRef: closeRef,
    onEscape: onClose,
  });
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center p-4 sm:items-center">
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
        className={`relative flex max-h-[calc(100dvh-2rem)] w-full flex-col rounded-card border border-border-strong/60 bg-surface shadow-high motion-safe:animate-rise ${widthClassName}`}
      >
        <header className="flex items-start justify-between gap-3 border-b border-divider px-5 py-4">
          <div className="min-w-0">
            <h2 id={titleId} className="font-display text-lg font-semibold tracking-tight">
              {title}
            </h2>
            {intro && <p className="mt-1 text-sm text-muted-strong">{intro}</p>}
          </div>
          <Button ref={closeRef} size="sm" variant="ghost" onClick={onClose}>
            {messages.common.close}
          </Button>
        </header>
        <div className="flex min-h-0 flex-col gap-5 overflow-y-auto px-5 py-4">{children}</div>
      </div>
    </div>
  );
}
