"use client";

import { useId, useRef } from "react";

import { FOCUS_RING } from "@/components/ui/button";
import { MediaImage } from "@/components/ui/media-image";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";

export interface LightboxImage {
  fileUrl: string;
  alt: string;
  title: string;
}

interface ImageLightboxProps {
  image: LightboxImage | null;
  onClose: () => void;
}

/** A full-size view of one image; Escape, the close button, or the backdrop closes it. */
export function ImageLightbox({ image, onClose }: ImageLightboxProps) {
  const messages = useMessages();
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const isOpen = image !== null;

  useModalFocus({ isOpen, containerRef: dialogRef, initialFocusRef: closeRef, onEscape: onClose });

  if (!image) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden="true" className="absolute inset-0 bg-media/80" onClick={onClose} />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative flex max-h-full w-full max-w-5xl flex-col gap-3"
      >
        <div className="flex items-center justify-between gap-3 text-media-foreground">
          <h2 id={titleId} className="text-base font-semibold">
            {image.title}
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
        <MediaImage
          fileUrl={image.fileUrl}
          alt={image.alt}
          sizes="(min-width: 1024px) 1024px, 100vw"
          isEager
          className="max-h-[80vh] w-full rounded-control object-contain"
        />
      </div>
    </div>
  );
}
