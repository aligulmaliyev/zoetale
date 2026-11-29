import type { ReactNode } from "react";

import { PublicFooter, PublicHeader } from "@/components/landing/public-chrome";
import { SessionHintProvider } from "@/components/landing/session-hint";
import { fetchPublicSignUp } from "@/lib/public-catalog";
import { hasSessionCookie } from "@/lib/session-hint-server";

/** The public pages (terms, privacy, refunds, acceptable use, contact): readable signed out,
 * with the landing's header and footer instead of the studio around them. */
export default async function PublicLayout({ children }: { children: ReactNode }) {
  const [hasSession, signUp] = await Promise.all([hasSessionCookie(), fetchPublicSignUp()]);
  return (
    <SessionHintProvider
      hasSession={hasSession}
      isSignupOpen={signUp.isSignupOpen}
      gift={signUp.gift}
    >
      <div className="flex min-h-full flex-1 flex-col bg-background text-foreground">
        <PublicHeader />
        <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
          {children}
        </main>
        <PublicFooter />
      </div>
    </SessionHintProvider>
  );
}
