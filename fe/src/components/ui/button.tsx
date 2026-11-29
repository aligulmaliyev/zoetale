import type { ComponentProps } from "react";

import { Spinner } from "@/components/ui/spinner";

/** `accent` is the amber "your turn" action (e.g. approving what waits for review); use it
 * only where the user's decision is what the page waits for. */
export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "accent";
export type ButtonSize = "sm" | "md" | "lg";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: "bg-primary text-primary-foreground hover:bg-primary-hover",
  secondary:
    "border border-border-strong bg-surface-subtle text-foreground hover:bg-surface-raised",
  ghost: "text-muted-strong hover:bg-surface-subtle hover:text-foreground",
  danger: "bg-danger text-danger-foreground shadow-low hover:bg-danger-strong",
  accent: "bg-accent text-accent-contrast-foreground shadow-low hover:bg-accent-strong",
};

// A minimum height, not a fixed one: a label that wraps (longer in some languages) grows the
// button instead of spilling out of it. The heights follow the density (28 / 32 / 36 px when
// compact).
const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "min-h-control gap-2 px-3 py-0.5 text-center text-xs",
  md: "min-h-control-lg gap-2 px-3 py-1 text-center text-sm",
  lg: "min-h-row gap-2 px-4 py-2 text-center text-sm",
};

export const FOCUS_RING =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

/** A text link inside an alert or paragraph; the focus ring takes the text colour. */
export const INLINE_LINK_CLASSES =
  "inline-block rounded-control font-medium underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current";

interface ButtonProps extends ComponentProps<"button"> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  isLoading?: boolean;
}

export function buttonClasses(variant: ButtonVariant = "secondary", size: ButtonSize = "md") {
  return `inline-flex items-center justify-center rounded-control font-medium transition-[background-color,border-color,color,box-shadow] duration-150 motion-reduce:transition-none disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS_RING} ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]}`;
}

export function Button({
  variant = "secondary",
  size = "md",
  isLoading = false,
  disabled,
  className = "",
  children,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || isLoading}
      aria-busy={isLoading || undefined}
      className={`${buttonClasses(variant, size)} ${className}`}
      {...rest}
    >
      {isLoading && <Spinner />}
      {children}
    </button>
  );
}
