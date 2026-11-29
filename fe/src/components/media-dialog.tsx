"use client";

import { useId, useRef, type ReactNode } from "react";

import { FOCUS_RING } from "@/components/ui/button";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";

/** A dark modal for media (a comparison, the whole cut); Escape, Close, or the backdrop
 * closes it. Mounted only while open. */
export function MediaDialog({
  title,
  onClose,
  widthClassName = "max-w-6xl",
  children,
}: {
  title: string;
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
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden="true" className="absolute inset-0 bg-media/85" onClick={onClose} />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`relative flex max-h-full w-full flex-col gap-3 overflow-y-auto ${widthClassName}`}
      >
        <div className="flex items-center justify-between gap-3 text-media-foreground">
          <h2 id={titleId} className="text-base font-semibold">
            {title}
          </h2>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            className={`rounded-control px-3 py-2 text-sm font-medium hover:bg-media-foreground/10 ${FOCUS_RING}`}
          >
            {messages.lightbox.close}
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
