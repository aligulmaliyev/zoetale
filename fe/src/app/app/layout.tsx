import type { Metadata } from "next";

import { AuthGate } from "@/components/auth-gate";

/** M46: the studio, under `/app`: only for a signed-in user who confirmed their age, and
 * never indexed by search engines. */
export const metadata: Metadata = {
  robots: { index: false, follow: false },
};

export default function StudioLayout({ children }: LayoutProps<"/app">) {
  return <AuthGate>{children}</AuthGate>;
}
