import type { Metadata } from "next";

import { LandingPage } from "@/components/landing/landing-page";
import { SessionHintProvider } from "@/components/landing/session-hint";
import { getServerLocale } from "@/i18n/server";
import { fetchPublicCatalog, fetchPublicSignUp } from "@/lib/public-catalog";
import { hasSessionCookie } from "@/lib/session-hint-server";
import { languageAlternates } from "@/lib/site";

export async function generateMetadata(): Promise<Metadata> {
  // M44: the landing in each language has its own URL (`?lang=az`), for hreflang.
  return { alternates: languageAlternates("/", await getServerLocale()) };
}

/** M46: `/` is always the landing; the studio is at `/app`. A visitor with a session sees
 * "Open studio" in place of "Sign in" and "Request access" (M47: "Start free" while sign-up
 * is open). */
export default async function HomePage() {
  const [hasSession, catalog, signUp] = await Promise.all([
    hasSessionCookie(),
    fetchPublicCatalog(),
    fetchPublicSignUp(),
  ]);
  return (
    <SessionHintProvider
      hasSession={hasSession}
      isSignupOpen={signUp.isSignupOpen}
      gift={signUp.gift}
    >
      <LandingPage catalog={catalog} />
    </SessionHintProvider>
  );
}
