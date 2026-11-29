import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Space_Grotesk } from "next/font/google";

import { ConnectionBanner } from "@/components/connection-banner";
import { DensityProvider } from "@/components/density-provider";
import { ThemeProvider } from "@/components/theme-provider";
import { ToastProvider } from "@/components/ui/toast";
import { QueryProvider } from "@/components/query-provider";
import { LocaleProvider } from "@/i18n/locale-provider";
import { getMessages } from "@/i18n/messages";
import { getServerLocale } from "@/i18n/server";
import { getServerDensity } from "@/lib/density-server";
import { OG_IMAGE, SITE_URL } from "@/lib/site";
import { getServerTheme } from "@/lib/theme-server";

import "./globals.css";

// "latin-ext" holds the Azerbaijani letters the basic Latin subset lacks (ə, ğ, ı, İ, ş).
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

// Display: the product name, page titles, and landing headlines.
const spaceGrotesk = Space_Grotesk({
  variable: "--font-space-grotesk",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

// Numbers: timecodes, durations, counts, and costs (tabular figures, `timecode`).
const jetBrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

export async function generateMetadata(): Promise<Metadata> {
  const messages = getMessages(await getServerLocale());
  // M40 §E: "Zoetale AI" where people find us; "{Page} · Zoetale AI" on every other page.
  const title = messages.app.siteName;
  return {
    metadataBase: new URL(SITE_URL),
    title: { default: title, template: `%s · ${messages.app.siteName}` },
    description: messages.app.tagline,
    applicationName: messages.app.siteName,
    openGraph: {
      type: "website",
      siteName: messages.app.siteName,
      title,
      description: messages.app.tagline,
      images: [{ url: OG_IMAGE.url, width: OG_IMAGE.width, height: OG_IMAGE.height, alt: title }],
    },
    twitter: {
      card: "summary_large_image",
      title,
      description: messages.app.tagline,
      images: [OG_IMAGE.url],
    },
  };
}

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0e0f12" },
    { media: "(prefers-color-scheme: light)", color: "#f6f5f2" },
  ],
};

export default async function RootLayout({ children, modal }: LayoutProps<"/">) {
  const locale = await getServerLocale();
  const theme = await getServerTheme();
  const density = await getServerDensity();
  const messages = getMessages(locale);
  return (
    <html
      lang={locale}
      data-theme={theme}
      data-density={density}
      className={`${inter.variable} ${spaceGrotesk.variable} ${jetBrainsMono.variable} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <a
          href="#main"
          className="sr-only rounded-control bg-primary px-4 py-2 text-sm font-medium text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50"
        >
          {messages.common.skipToContent}
        </a>
        <LocaleProvider initialLocale={locale}>
          <ThemeProvider initialTheme={theme}>
            <DensityProvider initialDensity={density}>
              <QueryProvider>
                <ToastProvider>
                  <ConnectionBanner />
                  {children}
                  {modal}
                </ToastProvider>
              </QueryProvider>
            </DensityProvider>
          </ThemeProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
