import { readFile } from "node:fs/promises";
import path from "node:path";

import { ImageResponse } from "next/og";

/**
 * M44: a page's social preview in the brand's OG style (`plans/brand/social/`): the dark
 * ground with a soft spotlight glow, the logo, and the page's line. These colours are the
 * picture's own (it is an image, not interface), the brand's ground and text. Rendered with
 * the font `next/og` bundles, so nothing is fetched.
 */
export const OG_SIZE = { width: 1200, height: 630 } as const;

const GROUND = "#0E0F12";
const TEXT = "#EDEBE6";
const MUTED = "#A9A69E";

export async function brandOgImage(title: string, line: string): Promise<ImageResponse> {
  const logo = await readFile(path.join(process.cwd(), "public/brand/zoetale-logo-on-dark.svg"));
  const logoSrc = `data:image/svg+xml;base64,${logo.toString("base64")}`;
  return new ImageResponse(
    <div
      style={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        gap: 40,
        padding: "0 96px",
        background: `radial-gradient(circle at 50% 42%, rgba(255,107,61,0.16), rgba(255,107,61,0) 60%), ${GROUND}`,
        color: TEXT,
      }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- next/og renders plain img */}
      <img src={logoSrc} width={490} height={120} alt="" />
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ fontSize: 64, fontWeight: 600, letterSpacing: -1.5 }}>{title}</div>
        <div style={{ fontSize: 30, color: MUTED }}>{line}</div>
      </div>
    </div>,
    { ...OG_SIZE },
  );
}
