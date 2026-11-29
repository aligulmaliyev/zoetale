import type { Locale } from "@/i18n/locales";
import type { Messages } from "@/i18n/messages";
import type { NotificationItem } from "@/lib/api-client";
import { localized } from "@/lib/billing";

/** What a notification shows: its words in the interface language, and an amount of credits
 * shown with the credit icon (null when it has none). */
export type InboxContent = {
  title: string;
  body: string;
  linkLabel: string;
  credits: number | null;
};

function text(data: Record<string, unknown>, key: string): string {
  const value = data[key];
  return typeof value === "string" ? value : "";
}

function count(data: Record<string, unknown>, key: string): number {
  const value = data[key];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/**
 * M51: an announcement carries its own words (en, az); a system notification has none, and
 * its words come from the catalogue, built from its event and data (the title of the work,
 * the credits). Pure.
 */
export function inboxContent(
  item: NotificationItem,
  locale: Locale,
  messages: Messages,
): InboxContent {
  const inbox = messages.inbox;
  const data = item.data as Record<string, unknown>;
  const title = text(data, "title");
  switch (item.event) {
    case "video_ready": {
      const words = data.is_compilation === true ? inbox.compilationReady : inbox.videoReady;
      return { title: words.title, body: words.body(title), linkLabel: words.link, credits: null };
    }
    case "export_ready":
      return {
        title: inbox.exportReady.title,
        body: inbox.exportReady.body(title),
        linkLabel: inbox.exportReady.link,
        credits: null,
      };
    case "work_paused":
      return {
        title: inbox.workPaused.title,
        body: inbox.workPaused.body(Math.max(1, count(data, "clip_count")), title),
        linkLabel: inbox.workPaused.link,
        credits: count(data, "credits_needed") || null,
      };
    case "credits_returned":
      return {
        title: inbox.creditsReturned.title,
        body: inbox.creditsReturned.body(Math.max(1, count(data, "count")), title),
        linkLabel: inbox.creditsReturned.link,
        credits: count(data, "credits") || null,
      };
    case "credits_gifted": {
      const name =
        data.gift_name && typeof data.gift_name === "object"
          ? localized(data.gift_name as Record<string, string>, locale)
          : "";
      return {
        title: inbox.creditsGifted.title,
        body: name ? inbox.creditsGifted.bodyGift(name) : inbox.creditsGifted.bodyTeam,
        linkLabel: inbox.creditsGifted.link,
        credits: count(data, "credits") || null,
      };
    }
    case "credits_removed": {
      const name =
        data.item && typeof data.item === "object"
          ? localized(data.item as Record<string, string>, locale)
          : "";
      const words = inbox.creditsRemoved;
      const body = !name
        ? words.body
        : data.is_pack === true
          ? words.bodyPack(name)
          : words.bodyPlan(name);
      return {
        title: words.title,
        body,
        linkLabel: words.link,
        credits: count(data, "credits") || null,
      };
    }
    case "balance_low":
      return {
        title: inbox.balanceLow.title,
        body: inbox.balanceLow.body,
        linkLabel: inbox.balanceLow.link,
        credits: count(data, "available"),
      };
    default:
      return {
        title: localized(item.title, locale),
        body: localized(item.body, locale),
        linkLabel: localized(item.link_label, locale),
        credits: null,
      };
  }
}

/** The unread count on the bell: "9+" above nine. */
export function unreadBadge(unread: number): string | null {
  if (unread <= 0) {
    return null;
  }
  return unread > 9 ? "9+" : String(unread);
}

/** Whether a modal dialog is open (a paid confirmation, the gift offer): the pop-up waits
 * until it closes. */
export function isAnotherDialogOpen(root: ParentNode): boolean {
  return root.querySelector('[aria-modal="true"]') !== null;
}
