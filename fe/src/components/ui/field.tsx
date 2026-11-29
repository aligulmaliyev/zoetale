import { useId, type ReactNode } from "react";

export const INPUT_CLASSES =
  "block h-10 w-full rounded-control border border-border-strong/70 bg-surface-inset px-3 text-sm text-foreground placeholder:text-muted transition-colors hover:border-border-strong focus-visible:border-focus focus-visible:outline-2 focus-visible:outline-focus/40 disabled:cursor-not-allowed disabled:opacity-60 aria-invalid:border-danger motion-reduce:transition-none";

export interface FieldControlProps {
  id: string;
  "aria-invalid": boolean | undefined;
  "aria-describedby": string | undefined;
}

interface FieldProps {
  label: string;
  hint?: string | null;
  error?: string;
  children: (props: FieldControlProps) => ReactNode;
}

/** A labelled form control with an optional hint and error, wired up for screen readers. */
export function Field({ label, hint, error, children }: FieldProps) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ");
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": describedBy || undefined,
      })}
      {hint && (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="text-xs font-medium text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
