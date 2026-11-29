"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Credits } from "@/components/credits";
import { Button, buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { PanelDialog } from "@/components/ui/panel-dialog";
import { Zoe } from "@/components/zoe";
import {
  useMarkAllNotificationsRead,
  useMarkNotificationPopupShown,
  useMarkNotificationRead,
  useMarkNotificationsSeen,
  useNotifications,
} from "@/hooks/use-notifications";
import { usePopover } from "@/hooks/use-popover";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { formatDateTime } from "@/i18n/format";
import type { NotificationItem } from "@/lib/api-client";
import { inboxContent, isAnotherDialogOpen, unreadBadge } from "@/lib/inbox";

const LEVEL_DOTS: Record<NotificationItem["level"], string> = {
  info: "bg-info",
  success: "bg-success",
  warning: "bg-accent",
};

/** A notification's link: a studio page in the same tab, anything else in a new one. */
function NotificationLink({
  href,
  className,
  onClick,
  children,
}: {
  href: string;
  className: string;
  onClick: () => void;
  children: ReactNode;
}) {
  if (href.startsWith("/")) {
    return (
      <Link href={href} className={className} onClick={onClick}>
        {children}
      </Link>
    );
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={className}
      onClick={onClick}
    >
      {children}
    </a>
  );
}

/**
 * M51: the bell in the top bar with the unread count. Its panel lists the newest 50
 * notifications; opening it marks them seen, clicking one marks it read.
 */
export function NotificationBell({ pathname }: { pathname: string }) {
  const messages = useMessages();
  const text = messages.inbox;
  const notifications = useNotifications();
  const markSeen = useMarkNotificationsSeen();
  const markAllRead = useMarkAllNotificationsRead();
  const markRead = useMarkNotificationRead();
  const { isOpen, setIsOpen, containerRef, buttonRef } = usePopover(pathname);
  const items = notifications.data?.items ?? [];
  const unread = notifications.data?.unread_count ?? 0;
  const badge = unreadBadge(unread);
  const hasUnseen = items.some((item) => item.seen_at === null);

  const toggle = () => {
    const opening = !isOpen;
    setIsOpen(opening);
    if (opening && hasUnseen) {
      markSeen.mutate();
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={unread > 0 ? text.bellUnread(unread) : text.bell}
        title={text.bell}
        onClick={toggle}
        className={`relative flex size-7 items-center justify-center rounded-control text-muted hover:bg-surface-raised hover:text-foreground ${FOCUS_RING}`}
      >
        <Icon name="bell" className="size-4" />
        {badge && (
          <span
            aria-hidden="true"
            className="timecode absolute -top-0.5 -right-0.5 flex h-3.5 min-w-3.5 items-center justify-center rounded-pill bg-primary px-1 text-[10px] leading-none font-semibold text-primary-foreground"
          >
            {badge}
          </span>
        )}
      </button>
      {isOpen && (
        <div
          role="dialog"
          aria-label={text.title}
          className="fixed inset-x-2 top-11 z-40 flex max-h-[min(36rem,calc(100dvh-4rem))] flex-col rounded-card border border-border-strong bg-surface shadow-high sm:absolute sm:inset-x-auto sm:top-full sm:right-0 sm:mt-2 sm:w-96"
        >
          <header className="flex items-center justify-between gap-3 border-b border-divider px-3 py-2">
            <h2 className="text-sm font-semibold">{text.title}</h2>
            <Button
              size="sm"
              variant="ghost"
              disabled={unread === 0}
              isLoading={markAllRead.isPending}
              onClick={() => markAllRead.mutate()}
            >
              {text.markAllRead}
            </Button>
          </header>
          {notifications.isError ? (
            <p className="px-3 py-6 text-center text-sm text-muted">{text.loadError}</p>
          ) : items.length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-muted">{text.empty}</p>
          ) : (
            <ul className="flex min-h-0 flex-col overflow-y-auto py-1">
              {items.map((item) => (
                <NotificationRow
                  key={item.id}
                  item={item}
                  onRead={() => {
                    if (item.read_at === null) {
                      markRead.mutate(item.id);
                    }
                  }}
                  onNavigate={() => setIsOpen(false)}
                />
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

function NotificationRow({
  item,
  onRead,
  onNavigate,
}: {
  item: NotificationItem;
  onRead: () => void;
  onNavigate: () => void;
}) {
  const messages = useMessages();
  const { locale } = useLocale();
  const content = inboxContent(item, locale, messages);
  const isUnread = item.read_at === null;
  const rowClasses = `flex w-full gap-3 px-3 py-2.5 text-left hover:bg-surface-raised ${FOCUS_RING}`;
  const body = (
    <>
      <span
        aria-hidden="true"
        className={`mt-1.5 size-[7px] shrink-0 rounded-pill ${isUnread ? LEVEL_DOTS[item.level] : "bg-transparent"}`}
      />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex items-start justify-between gap-2">
          <span
            className={`text-sm ${isUnread ? "font-semibold" : "font-medium text-muted-strong"}`}
          >
            {content.title}
          </span>
          {content.credits !== null && <Credits value={content.credits} size="sm" />}
        </span>
        {content.body && <span className="text-xs text-muted-strong">{content.body}</span>}
        <span className="flex flex-wrap items-center gap-x-2 text-2xs text-faint">
          <time dateTime={item.starts_at}>{formatDateTime(item.starts_at, locale)}</time>
          {isUnread && <span className="sr-only">{messages.inbox.unread}</span>}
          {item.link && content.linkLabel && (
            <span className="font-medium text-primary-ink">{content.linkLabel}</span>
          )}
        </span>
      </span>
    </>
  );
  return (
    <li>
      {item.link ? (
        <NotificationLink
          href={item.link}
          className={rowClasses}
          onClick={() => {
            onRead();
            onNavigate();
          }}
        >
          {body}
        </NotificationLink>
      ) : (
        <button type="button" className={rowClasses} onClick={onRead}>
          {body}
        </button>
      )}
    </li>
  );
}

/**
 * M51: a live notification marked as a pop-up that this user has never been shown opens
 * once, oldest first, as a modal: "Got it" and its link. It waits while another dialog is
 * open (a paid confirmation, the gift offer), checked on every poll and on focus.
 */
export function NotificationPopup() {
  const notifications = useNotifications();
  const markShown = useMarkNotificationPopupShown();
  const markRead = useMarkNotificationRead();
  const [open, setOpen] = useState<NotificationItem | null>(null);
  const shownIds = useRef(new Set<string>());
  const next = notifications.data?.popup ?? null;
  const { mutate: markShownMutate } = markShown;

  const tryOpen = useCallback(() => {
    if (open !== null || next === null || shownIds.current.has(next.id)) {
      return;
    }
    if (isAnotherDialogOpen(document)) {
      return;
    }
    shownIds.current.add(next.id);
    setOpen(next);
    markShownMutate(next.id);
  }, [open, next, markShownMutate]);

  useEffect(() => {
    // After the poll's answer (and after other dialogs had a chance to mount).
    const timer = window.setTimeout(tryOpen, 600);
    window.addEventListener("focus", tryOpen);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", tryOpen);
    };
  }, [tryOpen, notifications.dataUpdatedAt]);

  if (open === null) {
    return null;
  }
  const close = () => {
    markRead.mutate(open.id);
    setOpen(null);
  };
  return <NotificationPopupDialog item={open} onClose={close} />;
}

export function NotificationPopupDialog({
  item,
  onClose,
}: {
  item: NotificationItem;
  onClose: () => void;
}) {
  const messages = useMessages();
  const { locale } = useLocale();
  const content = inboxContent(item, locale, messages);
  return (
    <PanelDialog title={content.title} onClose={onClose} widthClassName="max-w-md">
      <div className="flex flex-col items-center gap-4 text-center text-sm">
        {item.event === "credits_gifted" && <Zoe pose="happy" size={112} />}
        {content.credits !== null && <Credits value={content.credits} size="lg" />}
        {content.body && <p className="whitespace-pre-line text-muted-strong">{content.body}</p>}
        <div className="flex flex-wrap justify-center gap-2 self-stretch sm:self-center">
          <Button onClick={onClose} variant={item.link ? "secondary" : "primary"}>
            {messages.inbox.gotIt}
          </Button>
          {item.link && content.linkLabel && (
            <NotificationLink
              href={item.link}
              className={buttonClasses("primary")}
              onClick={onClose}
            >
              {content.linkLabel}
            </NotificationLink>
          )}
        </div>
      </div>
    </PanelDialog>
  );
}
