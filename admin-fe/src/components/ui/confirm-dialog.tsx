"use client";

import { useId, useRef, type ReactNode } from "react";

import { Button, type ButtonVariant } from "@/components/ui/button";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";

interface ConfirmDialogProps {
  isOpen: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  isConfirming?: boolean;
  /** The confirm button waits for this to be false (e.g. until a typed email matches). */
  isConfirmDisabled?: boolean;
  /** Danger by default; a non-destructive confirmation uses primary. */
  confirmVariant?: ButtonVariant;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({
  isOpen,
  title,
  children,
  confirmLabel,
  isConfirming = false,
  isConfirmDisabled = false,
  confirmVariant = "danger",
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const messages = useMessages();
  const titleId = useId();
  const bodyId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useModalFocus({
    isOpen,
    containerRef: dialogRef,
    initialFocusRef: cancelRef,
    onEscape: () => {
      if (!isConfirming) {
        onCancel();
      }
    },
  });

  if (!isOpen) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-4 sm:items-center">
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-overlay/60 backdrop-blur-sm"
        onClick={isConfirming ? undefined : onCancel}
      />
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={bodyId}
        className="relative w-full max-w-md rounded-card border border-border-strong/60 bg-surface p-6 shadow-high motion-safe:animate-rise"
      >
        <h2 id={titleId} className="font-display text-lg font-semibold tracking-tight">
          {title}
        </h2>
        <div id={bodyId} className="mt-2 text-sm text-muted-strong">
          {children}
        </div>
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button ref={cancelRef} onClick={onCancel} disabled={isConfirming}>
            {messages.common.cancel}
          </Button>
          {/* Called without the click event: handlers with an optional argument (the Script
              page's `handleGenerate(source?)`) must not receive it as their input. */}
          <Button
            variant={confirmVariant}
            onClick={() => onConfirm()}
            isLoading={isConfirming}
            disabled={isConfirmDisabled}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
