import type { ReactNode } from "react";

interface MediaFrameProps {
  children: ReactNode;
  className?: string;
  /** Crop marks in the corners, as on a viewfinder. */
  hasMarks?: boolean;
}

/** A black viewer surface for an image or clip, with optional viewfinder corner marks. */
export function MediaFrame({ children, className = "", hasMarks = true }: MediaFrameProps) {
  return (
    <div className={`relative overflow-hidden bg-media text-media-foreground ${className}`}>
      {children}
      {hasMarks && <CropMarks />}
    </div>
  );
}

export function CropMarks() {
  const mark = "pointer-events-none absolute size-3 border-media-foreground/50";
  return (
    <span aria-hidden="true">
      <span className={`${mark} top-2 left-2 border-t border-l`} />
      <span className={`${mark} top-2 right-2 border-t border-r`} />
      <span className={`${mark} bottom-2 left-2 border-b border-l`} />
      <span className={`${mark} right-2 bottom-2 border-r border-b`} />
    </span>
  );
}
