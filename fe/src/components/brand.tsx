import Link from "next/link";
import { useId } from "react";

import { FOCUS_RING } from "@/components/ui/button";

/*
 * Zoetale's mark, Unfold (`plans/brand/BRAND.md`): one rounded square (42 units, radius 12) cut
 * along its diagonal with a 4.4-unit gap; the lower-right half is lit (the brand gradient) and
 * hinged at the bottom-left corner, opened 11 degrees. Never change the angle, the gap, or the
 * radius; never recolour the halves, outline, or rotate the mark. Drawn from the brand files'
 * geometry (`zoetale-mark-*.svg`, `zoetale-logo-*.svg`); the wordmark is their outlined path,
 * never live text. The unlit half and the wordmark are `currentColor` in `text-foreground`,
 * which is the files' #EDEBE6 on dark and #17181C on light.
 */

const MARK_VIEW_BOX = "8.6 10.97 48 48";
const LOGO_VIEW_BOX = "8.6 10.97 196.3 48";
// The lit half's hinge: the square's bottom-left corner.
const LID_ROTATION = "rotate(11 9 53)";
// `zoetale` in Space Grotesk 600, -3.5% tracking, outlined (from `zoetale-logo-mono.svg`).
const WORDMARK_PATH = [
  "M54 0V-138L336 -384V-399H64V-494H460V-356L178 -110V-95H468V0Z",
  "M791.0 14Q717.0 14 658.5 -16.5Q600.0 -47 566.5 -103.5Q533.0 -160 533.0 -239V-255Q533.0 -334 566.5 -391.0Q600.0 -448 658.5 -478.0Q717.0 -508 791.0 -508Q865.0 -508 923.0 -478.0Q981.0 -448 1014.5 -391.0Q1048.0 -334 1048.0 -255V-239Q1048.0 -160 1014.5 -103.5Q981.0 -47 923.0 -16.5Q865.0 14 791.0 14ZM791.0 -88Q854.0 -88 894.0 -128.5Q934.0 -169 934.0 -242V-252Q934.0 -325 894.0 -365.5Q854.0 -406 791.0 -406Q728.0 -406 688.0 -365.5Q648.0 -325 648.0 -252V-242Q648.0 -169 688.0 -128.5Q728.0 -88 791.0 -88Z",
  "M1361.0 14Q1287.0 14 1230.5 -17.5Q1174.0 -49 1142.5 -106.5Q1111.0 -164 1111.0 -241V-253Q1111.0 -331 1142.0 -388.0Q1173.0 -445 1229.0 -476.5Q1285.0 -508 1358.0 -508Q1430.0 -508 1484.0 -476.5Q1538.0 -445 1568.0 -388.0Q1598.0 -331 1598.0 -255V-214H1227.0Q1229.0 -156 1268.0 -121.0Q1307.0 -86 1364.0 -86Q1420.0 -86 1447.0 -110.5Q1474.0 -135 1488.0 -166L1583.0 -117Q1569.0 -90 1542.5 -59.5Q1516.0 -29 1472.0 -7.5Q1428.0 14 1361.0 14ZM1228.0 -301H1481.0Q1477.0 -350 1443.5 -379.0Q1410.0 -408 1357.0 -408Q1302.0 -408 1269.0 -379.0Q1236.0 -350 1228.0 -301Z",
  "M1869.0 0Q1821.0 0 1792.5 -28.5Q1764.0 -57 1764.0 -106V-399H1635.0V-494H1764.0V-653H1879.0V-494H2021.0V-399H1879.0V-125Q1879.0 -95 1907.0 -95H2006.0V0Z",
  "M2256.0 14Q2204.0 14 2162.0 -4.5Q2120.0 -23 2095.5 -58.0Q2071.0 -93 2071.0 -144Q2071.0 -194 2095.5 -228.0Q2120.0 -262 2163.0 -279.5Q2206.0 -297 2261.0 -297H2404.0V-327Q2404.0 -366 2380.0 -390.5Q2356.0 -415 2305.0 -415Q2255.0 -415 2229.5 -391.5Q2204.0 -368 2196.0 -331L2090.0 -366Q2102.0 -405 2128.5 -437.0Q2155.0 -469 2199.0 -488.5Q2243.0 -508 2307.0 -508Q2404.0 -508 2459.5 -459.5Q2515.0 -411 2515.0 -319V-125Q2515.0 -95 2543.0 -95H2585.0V0H2504.0Q2468.0 0 2445.0 -18.0Q2422.0 -36 2422.0 -67V-69H2405.0Q2399.0 -55 2384.0 -35.0Q2369.0 -15 2338.5 -0.5Q2308.0 14 2256.0 14ZM2275.0 -80Q2332.0 -80 2368.0 -112.5Q2404.0 -145 2404.0 -200V-210H2268.0Q2231.0 -210 2208.0 -194.0Q2185.0 -178 2185.0 -147Q2185.0 -117 2209.0 -98.5Q2233.0 -80 2275.0 -80Z",
  "M2645.0 0V-700H2760.0V0Z",
  "M3097.0 14Q3023.0 14 2966.5 -17.5Q2910.0 -49 2878.5 -106.5Q2847.0 -164 2847.0 -241V-253Q2847.0 -331 2878.0 -388.0Q2909.0 -445 2965.0 -476.5Q3021.0 -508 3094.0 -508Q3166.0 -508 3220.0 -476.5Q3274.0 -445 3304.0 -388.0Q3334.0 -331 3334.0 -255V-214H2963.0Q2965.0 -156 3004.0 -121.0Q3043.0 -86 3100.0 -86Q3156.0 -86 3183.0 -110.5Q3210.0 -135 3224.0 -166L3319.0 -117Q3305.0 -90 3278.5 -59.5Q3252.0 -29 3208.0 -7.5Q3164.0 14 3097.0 14ZM2964.0 -301H3217.0Q3213.0 -350 3179.5 -379.0Q3146.0 -408 3093.0 -408Q3038.0 -408 3005.0 -379.0Q2972.0 -350 2964.0 -301Z",
].join(" ");

// `tile`: the mark on the gradient app-icon tile (`zoetale-app-icon-gradient.svg`): white,
// its lit half at 62 %.
type Tone = "color" | "mono" | "tile";

/**
 * The mark's two halves inside an `<svg>` with the mark's coordinates. `lidClassName` animates
 * the lit half (its CSS transform replaces the static 11 degrees, see `globals.css`). Ids come
 * from `useId`, so several marks on one page never share a gradient or a clip path.
 */
function MarkShapes({ tone = "color", lidClassName }: { tone?: Tone; lidClassName?: string }) {
  const id = `zt${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const rect = { x: 9, y: 11, width: 42, height: 42, rx: 12 };
  return (
    <>
      <defs>
        <linearGradient id={`${id}-light`} x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="#ff3d6e" />
          <stop offset=".55" stopColor="#ff6b3d" />
          <stop offset="1" stopColor="#ffb547" />
        </linearGradient>
        <clipPath id={`${id}-unlit`}>
          <polygon points="-20,-20 77.8,-20 -20,77.8" />
        </clipPath>
        <clipPath id={`${id}-lit`}>
          <polygon points="82.2,-20 84,-20 84,84 -20,84 -20,82.2" />
        </clipPath>
      </defs>
      <g clipPath={`url(#${id}-unlit)`}>
        <rect {...rect} fill={tone === "tile" ? "#ffffff" : "currentColor"} />
      </g>
      <g transform={lidClassName === undefined ? LID_ROTATION : undefined} className={lidClassName}>
        <g clipPath={`url(#${id}-lit)`}>
          <rect
            {...rect}
            fill={
              tone === "mono"
                ? "currentColor"
                : tone === "tile"
                  ? "rgba(255,255,255,.62)"
                  : `url(#${id}-light)`
            }
          />
        </g>
      </g>
    </>
  );
}

/** The mark alone (decorative: the link or button around it carries the name). At least 16 px. */
export function BrandMark({
  className = "size-8",
  tone = "color",
}: {
  className?: string;
  tone?: Tone;
}) {
  return (
    <svg
      aria-hidden="true"
      viewBox={MARK_VIEW_BOX}
      className={`min-h-4 min-w-4 shrink-0 text-foreground ${className}`}
    >
      <MarkShapes tone={tone} />
    </svg>
  );
}

/** The gradient app-icon tile (the brand gradient's tile use): a rounded square with the white
 * mark. Decorative. */
export function BrandTile({ className = "size-11" }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center rounded-[22.5%] bg-[image:var(--brand-gradient)] shadow-low ${className}`}
    >
      <svg viewBox={MARK_VIEW_BOX} className="size-[56%]">
        <MarkShapes tone="tile" />
      </svg>
    </span>
  );
}

const LOGO_SIZES = {
  md: "h-7",
  lg: "h-10",
  // M40: the landing hero's brand moment, at least 200 px wide on a phone and 280 px from `sm`.
  xl: "h-[3.125rem] sm:h-[4.5rem]",
} as const;

type LogoSize = keyof typeof LOGO_SIZES;

/**
 * The logo: the mark and the wordmark. At least 96 px wide. With `name` it stands alone and is
 * named by it; inside a link (`BrandLink`) the link names it. `isAnimated` plays the logo sting
 * once (the lit half swings open, then the wordmark slides out from behind it; reduced motion
 * shows the final frame, which equals the static logo).
 */
export function BrandLogo({
  size = "md",
  name,
  tone = "color",
  isAnimated = false,
  className = "",
}: {
  size?: LogoSize;
  name?: string;
  tone?: Tone;
  isAnimated?: boolean;
  className?: string;
}) {
  const label = name === undefined ? { "aria-hidden": true } : { role: "img", "aria-label": name };
  const revealId = `zt${useId().replace(/[^a-zA-Z0-9_-]/g, "")}-reveal`;
  return (
    <svg
      {...label}
      viewBox={LOGO_VIEW_BOX}
      className={`aspect-[1963/480] w-auto min-w-24 shrink-0 text-foreground ${LOGO_SIZES[size]} ${className}`}
    >
      <MarkShapes tone={tone} lidClassName={isAnimated ? "logo-sting-lid" : undefined} />
      {isAnimated ? (
        // The sting reveals the wordmark through a clip rect in user units that slides in from
        // the left. Its resting place (no transform) covers the whole wordmark, so the last
        // frame, and the reduced-motion frame, is exactly the static logo.
        <>
          <defs>
            <clipPath id={revealId}>
              <rect className="logo-sting-reveal" x="60" y="8" width="150" height="54" />
            </clipPath>
          </defs>
          <g clipPath={`url(#${revealId})`}>
            <g className="logo-sting-wordmark">
              <path
                transform="translate(66.159 45.1) scale(0.0415)"
                d={WORDMARK_PATH}
                fill="currentColor"
              />
            </g>
          </g>
        </>
      ) : (
        <path
          transform="translate(66.159 45.1) scale(0.0415)"
          d={WORDMARK_PATH}
          fill="currentColor"
        />
      )}
    </svg>
  );
}

/** The logo sting (`zoetale-logo-animated-on-*.svg`, played once): the landing hero, sign-in. */
export function LogoSting({
  size = "lg",
  name,
  className,
}: {
  size?: LogoSize;
  name?: string;
  className?: string;
}) {
  return <BrandLogo size={size} name={name} className={className} isAnimated />;
}

/**
 * A full-page loading state: the mark alone, its lit half opening and closing every 1.6 s,
 * the text under it. Inline and list loaders keep `Spinner`.
 */
export function LogoLoader({ label }: { label: string }) {
  return (
    <div
      role="status"
      className="flex flex-1 flex-col items-center justify-center gap-3 p-10 text-sm text-muted"
    >
      <svg aria-hidden="true" viewBox={MARK_VIEW_BOX} className="size-10 shrink-0 text-foreground">
        <MarkShapes lidClassName="logo-loader-lid" />
      </svg>
      {label}
    </div>
  );
}

// Clear space: a quarter of the mark's height on every side, given as padding and taken back
// with a negative margin so the layout around the link does not move.
const CLEAR_SPACE = {
  md: "-m-1.5 p-1.5",
  lg: "-m-2.5 p-2.5",
  xl: "-m-3 p-3",
} as const;

/** The logo as a link home, named by `name`. */
export function BrandLink({
  name,
  href = "/",
  size = "md",
  isAnimated = false,
}: {
  name: string;
  href?: string;
  size?: LogoSize;
  isAnimated?: boolean;
}) {
  return (
    <Link
      href={href}
      aria-label={name}
      className={`flex min-w-0 shrink-0 items-center rounded-control ${CLEAR_SPACE[size]} ${FOCUS_RING}`}
    >
      <BrandLogo size={size} isAnimated={isAnimated} />
    </Link>
  );
}
