"use client";

import { Alert } from "@/components/ui/alert";
import { usePlatformStatus } from "@/hooks/use-platform";
import { useStoredFlag } from "@/hooks/use-stored-flag";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import type { AnnouncementRead } from "@/lib/api-client";

/** The text in the interface language, else English, else any language the admin wrote. */
export function localizedText(text: Record<string, string>, locale: string): string {
  return (text[locale] || text.en || Object.values(text).find(Boolean) || "").trim();
}

function AnnouncementBanner({ announcement }: { announcement: AnnouncementRead }) {
  const { locale } = useLocale();
  const messages = useMessages();
  // Dismissed in this browser only (a convenience); maintenance notes cannot be dismissed.
  const [isDismissed, setIsDismissed] = useStoredFlag(
    `announcement-dismissed:${announcement.id}`,
    false,
  );
  const isMaintenance = announcement.level === "maintenance";
  const body = localizedText(announcement.text, locale);
  if (body === "" || (isDismissed && !isMaintenance)) return null;
  return (
    <Alert
      tone={announcement.level === "info" ? "info" : "warning"}
      title={isMaintenance ? messages.platform.maintenanceTitle : undefined}
      onDismiss={isMaintenance ? undefined : () => setIsDismissed(true)}
    >
      {body}
    </Alert>
  );
}

/**
 * M43: what the admins want everyone to know, under the top bar: maintenance (the studio is
 * read-only), engines paused with their reason, and announcements.
 */
export function PlatformBanners() {
  const { locale } = useLocale();
  const messages = useMessages();
  const status = usePlatformStatus();
  const data = status.data;
  if (!data) return null;
  const maintenanceText = localizedText(data.maintenance.message, locale);
  const hasAny =
    data.maintenance.is_on || data.paused_engines.length > 0 || data.announcements.length > 0;
  if (!hasAny) return null;
  return (
    <section
      aria-label={messages.platform.announcementsLabel}
      className="flex flex-col gap-2 px-4 pt-3 sm:px-6"
    >
      {data.maintenance.is_on && (
        <Alert tone="warning" title={messages.platform.maintenanceTitle}>
          {maintenanceText || messages.platform.maintenanceDefault}
        </Alert>
      )}
      {data.paused_engines.map((paused) => (
        <Alert
          key={paused.engine}
          tone="info"
          title={messages.platform.enginePaused(
            messages.platform.engineNames[paused.engine] ?? paused.engine,
          )}
        >
          {paused.reason ? `${paused.reason} ` : ""}
          {messages.platform.enginePausedHint}
        </Alert>
      ))}
      {data.announcements.map((announcement) => (
        <AnnouncementBanner key={announcement.id} announcement={announcement} />
      ))}
    </section>
  );
}
