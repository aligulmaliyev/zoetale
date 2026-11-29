import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Space_Grotesk } from "next/font/google";

import { AdminGate } from "@/components/admin-gate";
import { ConnectionBanner } from "@/components/connection-banner";
import { QueryProvider } from "@/components/query-provider";
import { ThemeProvider } from "@/components/theme-provider";
import { ToastProvider } from "@/components/ui/toast";
import { LocaleProvider } from "@/i18n/locale-provider";
import { getMessages } from "@/i18n/messages";
import { getServerLocale } from "@/i18n/server";
import { getServerTheme } from "@/lib/theme-server";

import "./globals.css";

// "latin-ext" holds the Azerbaijani letters the basic Latin subset lacks (ə, ğ, ı, İ, ş).
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

// Display: the product name and page titles.
const spaceGrotesk = Space_Grotesk({
  variable: "--font-space-grotesk",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

// Numbers: counts, costs, IDs, and times (tabular figures, `timecode`).
const jetBrainsMono = JetBrains_Mono({
  variable: "--font-jetbrains-mono",
  subsets: ["latin", "latin-ext"],
  display: "swap",
});

export async function generateMetadata(): Promise<Metadata> {
  const messages = getMessages(await getServerLocale());
  return {
    title: {
      default: messages.app.title,
      template: `%s · ${messages.app.title}`,
    },
    description: messages.app.description,
    applicationName: messages.app.title,
    // The panel is private: never listed by search engines.
    robots: { index: false, follow: false },
  };
}

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0e0f12" },
    { media: "(prefers-color-scheme: light)", color: "#f6f5f2" },
  ],
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  const locale = await getServerLocale();
  const theme = await getServerTheme();
  const messages = getMessages(locale);
  return (
    <html
      lang={locale}
      data-theme={theme}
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
            <QueryProvider>
              <ToastProvider>
                <ConnectionBanner />
                <AdminGate>{children}</AdminGate>
              </ToastProvider>
            </QueryProvider>
          </ThemeProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
