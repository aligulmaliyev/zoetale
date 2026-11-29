"use client";

import { MediaImage } from "@/components/ui/media-image";
import { useMessages } from "@/i18n/locale-provider";
import type { CharacterRead } from "@/lib/api-client";
import { avatarTone, currentDesign, initials } from "@/lib/characters";

type AvatarSize = "xs" | "sm" | "md" | "lg";

const SIZE_CLASSES: Record<AvatarSize, string> = {
  xs: "size-5 text-[0.55rem]",
  sm: "size-8 text-xs",
  md: "size-11 text-sm",
  lg: "size-16 text-lg",
};

const SIZES: Record<AvatarSize, string> = { xs: "20px", sm: "32px", md: "44px", lg: "64px" };

interface CharacterAvatarProps {
  /** Null: the narrator. */
  character: Pick<CharacterRead, "name" | "designs"> | null;
  size?: AvatarSize;
}

/**
 * A round portrait cropped from the main design (its top, where the face is), or the
 * initials on a colour picked from the name. The narrator gets a microphone.
 */
export function CharacterAvatar({ character, size = "md" }: CharacterAvatarProps) {
  const messages = useMessages();
  const base = `relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-pill font-semibold ring-1 ring-border ${SIZE_CLASSES[size]}`;
  if (character === null) {
    return (
      <span aria-hidden="true" className={`${base} bg-border-strong text-muted-strong`}>
        <svg viewBox="0 0 20 20" fill="currentColor" className="size-1/2">
          <path d="M10 2a3 3 0 0 0-3 3v5a3 3 0 1 0 6 0V5a3 3 0 0 0-3-3Z" />
          <path d="M5 9.5a.75.75 0 0 0-1.5 0 6.5 6.5 0 0 0 5.75 6.46V18h-2a.75.75 0 0 0 0 1.5h5.5a.75.75 0 0 0 0-1.5h-2v-2.04A6.5 6.5 0 0 0 16.5 9.5a.75.75 0 0 0-1.5 0 5 5 0 0 1-10 0Z" />
        </svg>
      </span>
    );
  }
  const main = currentDesign(character, "main");
  if (main?.file_url) {
    return (
      <span className={`${base} bg-surface-subtle`}>
        <MediaImage
          fileUrl={main.file_url}
          alt={messages.character.avatarAlt(character.name)}
          sizes={SIZES[size]}
          isThumbnail
          className="size-full origin-top scale-150 object-cover object-top"
        />
      </span>
    );
  }
  return (
    <span aria-hidden="true" className={`${base} ${avatarTone(character.name)}`}>
      {initials(character.name)}
    </span>
  );
}
