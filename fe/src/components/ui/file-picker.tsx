"use client";

import type { ChangeEvent } from "react";

import { buttonClasses } from "@/components/ui/button";
import type { FieldControlProps } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { useMessages } from "@/i18n/locale-provider";
import { formatBytes } from "@/lib/export";

interface FilePickerProps {
  /** From `Field`: the label, hint, and error point at the hidden input. */
  control: FieldControlProps;
  files: File[];
  onChange: (files: File[]) => void;
  accept: string;
  isMultiple?: boolean;
  isDisabled?: boolean;
}

/**
 * A file input in the interface language: our own button and the chosen files (name, size,
 * remove), instead of the browser's "Choose Files / No file chosen", which follows the
 * browser's language. Choosing again replaces the choice, as the native input does.
 */
export function FilePicker({
  control,
  files,
  onChange,
  accept,
  isMultiple = false,
  isDisabled = false,
}: FilePickerProps) {
  const text = useMessages().filePicker;

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const chosen = Array.from(event.target.files ?? []);
    // Reset so choosing the same file again fires `change` again.
    event.target.value = "";
    if (chosen.length > 0) {
      onChange(chosen);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <label
          htmlFor={control.id}
          aria-disabled={isDisabled || undefined}
          className={`${buttonClasses("secondary", "sm")} cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-focus aria-disabled:cursor-not-allowed aria-disabled:opacity-60`}
        >
          <Icon name="upload" />
          {isMultiple ? text.chooseMany : text.chooseOne}
          <input
            {...control}
            type="file"
            accept={accept}
            multiple={isMultiple}
            disabled={isDisabled}
            onChange={handleChange}
            className="sr-only"
          />
        </label>
        {files.length === 0 && (
          <span className="text-sm text-muted">{isMultiple ? text.noneMany : text.noneOne}</span>
        )}
      </div>
      {files.length > 0 && (
        <ul className="flex flex-col gap-1">
          {files.map((file, index) => (
            <li
              key={`${file.name}-${file.size}-${file.lastModified}-${index}`}
              className="flex min-w-0 items-center gap-2 text-sm"
            >
              <span className="min-w-0 truncate">{file.name}</span>
              <span className="shrink-0 text-xs text-muted">{formatBytes(file.size)}</span>
              <button
                type="button"
                onClick={() => onChange(files.filter((_, position) => position !== index))}
                disabled={isDisabled}
                aria-label={text.remove(file.name)}
                className="-m-1 shrink-0 rounded-control p-1 text-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-60"
              >
                <Icon name="close" className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
