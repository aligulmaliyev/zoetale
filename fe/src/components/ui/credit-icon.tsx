"use client";

import { useId } from "react";

/**
 * M42: the credit icon (the Unfold coin, `plans/brand/icons/zoetale-credit*.svg`): a coin
 * cut on the mark's diagonal, its lit half turned 11° open. The plain half is
 * `currentColor`; the lit half is the brand gradient (`colour`) or `currentColor` too
 * (`mono`: inside buttons and muted text). At 16 px and below it uses the `-16` cut, which
 * stays readable. Decorative: the number beside it carries the accessible name.
 */
const CUTS = {
  regular: { plain: "-20,-20 81.17,-20 -20,81.17", lit: "86.83,-20 84,-20 84,84 -20,84 -20,86.83" },
  small: { plain: "-20,-20 79.48,-20 -20,79.48", lit: "88.52,-20 84,-20 84,84 -20,84 -20,88.52" },
} as const;

export type CreditIconVariant = "colour" | "mono";

export function CreditIcon({
  size = 14,
  variant = "colour",
  className,
}: {
  size?: number;
  variant?: CreditIconVariant;
  className?: string;
}) {
  const id = useId().replace(/:/g, "");
  const cut = size <= 16 ? CUTS.small : CUTS.regular;
  const gradient = `zc-g-${id}`;
  const plain = `zc-a-${id}`;
  const lit = `zc-b-${id}`;
  return (
    <svg
      viewBox="7.19 7.50 52.55 52.55"
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
      className={["inline-block shrink-0 align-[-0.125em]", className].filter(Boolean).join(" ")}
    >
      <defs>
        {variant === "colour" && (
          <linearGradient id={gradient} x1="0" y1="1" x2="1" y2="0">
            <stop offset="0" stopColor="#FF3D6E" />
            <stop offset=".55" stopColor="#FF6B3D" />
            <stop offset="1" stopColor="#FFB547" />
          </linearGradient>
        )}
        <clipPath id={plain}>
          <polygon points={cut.plain} />
        </clipPath>
        <clipPath id={lit}>
          <polygon points={cut.lit} />
        </clipPath>
      </defs>
      <circle cx="32" cy="32" r="24" fill="currentColor" clipPath={`url(#${plain})`} />
      <g transform="rotate(11 15.03 48.97)">
        <circle
          cx="32"
          cy="32"
          r="24"
          fill={variant === "colour" ? `url(#${gradient})` : "currentColor"}
          clipPath={`url(#${lit})`}
        />
      </g>
    </svg>
  );
}
