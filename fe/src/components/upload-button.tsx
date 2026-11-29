"use client";

import { useId, useState, type ChangeEvent } from "react";

import { Button, buttonClasses } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Spinner } from "@/components/ui/spinner";

/** M52: what an upload that can show a person asks before the file is chosen. */
export interface UploadConsent {
  /** "I have the permission of every person in these photos to use their likeness." */
  label: string;
  /** The file button's label once the consent is given ("Choose image"). */
  choose: string;
  cancel: string;
}

interface UploadButtonProps {
  label: string;
  busyLabel: string;
  accept: string;
  isDisabled?: boolean;
  /** M52: when set, the button first opens the consent; a file can be chosen only once it
   * is ticked, and it is asked again for every upload. */
  consent?: UploadConsent;
  /** Resolves when the upload is done; a rejection is shown by the caller. With `consent`,
   * `hasLikenessConsent` is true (the box was ticked); otherwise false. */
  onFile: (file: File, hasLikenessConsent: boolean) => Promise<unknown>;
}

/** A small button that opens the file picker and uploads the chosen file. */
export function UploadButton({
  label,
  busyLabel,
  accept,
  isDisabled = false,
  consent,
  onFile,
}: UploadButtonProps) {
  const inputId = useId();
  const consentId = useId();
  const [isUploading, setIsUploading] = useState(false);
  const [isConsentOpen, setIsConsentOpen] = useState(false);
  const [hasConsent, setHasConsent] = useState(false);
  const isOff = isDisabled || isUploading || (consent !== undefined && !hasConsent);

  function close() {
    setIsConsentOpen(false);
    setHasConsent(false);
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Reset so choosing the same file again fires `change` again.
    event.target.value = "";
    if (!file) {
      return;
    }
    setIsUploading(true);
    onFile(file, consent !== undefined && hasConsent)
      .catch(() => undefined)
      .finally(() => {
        setIsUploading(false);
        close();
      });
  }

  const fileButton = (
    <label
      htmlFor={inputId}
      aria-disabled={isOff || undefined}
      className={`${buttonClasses("ghost", "sm")} cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-focus aria-disabled:cursor-not-allowed aria-disabled:opacity-60`}
    >
      {isUploading ? <Spinner /> : <Icon name="upload" />}
      {isUploading ? busyLabel : consent ? consent.choose : label}
      <input
        id={inputId}
        type="file"
        accept={accept}
        disabled={isOff}
        onChange={handleChange}
        className="sr-only"
      />
    </label>
  );

  if (!consent) {
    return fileButton;
  }
  if (!isConsentOpen) {
    return (
      <Button
        size="sm"
        variant="ghost"
        disabled={isDisabled}
        onClick={() => setIsConsentOpen(true)}
      >
        <Icon name="upload" />
        {label}
      </Button>
    );
  }
  return (
    <div
      role="group"
      aria-label={label}
      className="flex basis-full flex-col gap-3 rounded-card border border-border bg-surface p-3 text-left"
    >
      <label htmlFor={consentId} className="flex items-start gap-2 text-sm">
        <input
          id={consentId}
          type="checkbox"
          checked={hasConsent}
          disabled={isDisabled || isUploading}
          onChange={(event) => setHasConsent(event.target.checked)}
          className="mt-0.5 size-4 shrink-0 accent-accent"
        />
        <span>{consent.label}</span>
      </label>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button size="sm" variant="ghost" disabled={isUploading} onClick={close}>
          {consent.cancel}
        </Button>
        {fileButton}
      </div>
    </div>
  );
}
