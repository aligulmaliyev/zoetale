"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useId, useState, type ReactNode } from "react";

import { BrandLogo } from "@/components/brand";
import { GlobalSearch } from "@/components/global-search";
import { SpendAlertBanner } from "@/components/spend-alert-banner";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { Badge } from "@/components/ui/badge";
import { Button, FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useToast } from "@/components/ui/toast";
import { useSignOut } from "@/hooks/use-admin";
import { useMessages } from "@/i18n/locale-provider";
import type { Messages } from "@/i18n/messages";
import type { MeRead } from "@/lib/api-client";
import { APP_URL, APP_VERSION } from "@/lib/config";

interface NavItem {
  href: string;
  icon: IconName;
  label: (messages: Messages) => string;
}

interface NavGroup {
  /** Null for the ungrouped items at the top and the bottom. */
  label: ((messages: Messages) => string) | null;
  items: readonly NavItem[];
}

/** M43: the sidebar in groups (Revenue, Users, Product, Operations). */
export const NAV_GROUPS: readonly NavGroup[] = [
  {
    label: null,
    items: [{ href: "/", icon: "home", label: (messages) => messages.nav.overview }],
  },
  {
    label: (messages) => messages.ops.navGroups.revenue,
    items: [
      { href: "/revenue", icon: "wallet", label: (messages) => messages.ops.nav.revenue },
      {
        href: "/subscriptions",
        icon: "refresh",
        label: (messages) => messages.ops.nav.subscriptions,
      },
      { href: "/transactions", icon: "list", label: (messages) => messages.ops.nav.transactions },
      { href: "/credits", icon: "sparkle", label: (messages) => messages.ops.nav.credits },
      { href: "/coupons", icon: "scissors", label: (messages) => messages.ops.nav.coupons },
      { href: "/gifts", icon: "sparkle", label: (messages) => messages.ops.nav.gifts },
      { href: "/catalog", icon: "grid", label: (messages) => messages.ops.nav.catalog },
    ],
  },
  {
    label: (messages) => messages.ops.navGroups.users,
    items: [
      { href: "/users", icon: "users", label: (messages) => messages.nav.users },
      { href: "/access", icon: "key", label: (messages) => messages.ops.nav.access },
    ],
  },
  {
    label: (messages) => messages.ops.navGroups.product,
    items: [
      { href: "/flags", icon: "sliders", label: (messages) => messages.ops.nav.flags },
      { href: "/engines", icon: "monitor", label: (messages) => messages.ops.nav.engines },
      { href: "/announcements", icon: "bell", label: (messages) => messages.ops.nav.announcements },
      {
        href: "/notifications",
        icon: "info",
        label: (messages) => messages.ops.nav.notifications,
      },
    ],
  },
  {
    label: (messages) => messages.ops.navGroups.operations,
    items: [
      { href: "/providers", icon: "globe", label: (messages) => messages.ops.nav.providers },
      { href: "/health", icon: "waveform", label: (messages) => messages.ops.nav.health },
      { href: "/jobs", icon: "clock", label: (messages) => messages.nav.jobs },
      { href: "/costs", icon: "wallet", label: (messages) => messages.nav.costs },
      { href: "/analytics", icon: "layers", label: (messages) => messages.ops.nav.analytics },
      { href: "/content", icon: "image", label: (messages) => messages.ops.nav.content },
      { href: "/emails", icon: "mail", label: (messages) => messages.ops.nav.emails },
    ],
  },
  {
    label: null,
    items: [
      { href: "/audit", icon: "review", label: (messages) => messages.nav.audit },
      { href: "/security", icon: "lock", label: (messages) => messages.nav.security },
    ],
  },
];

export const NAV_ITEMS: readonly NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

/** The nav item a path belongs to (`/users/…` is Users; a project view belongs to Jobs). */
export function activeNavHref(pathname: string): string {
  if (pathname.startsWith("/projects/")) return "/jobs";
  const match = NAV_ITEMS.filter((item) => item.href !== "/").find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );
  return match?.href ?? "/";
}

function Brand() {
  const messages = useMessages();
  return (
    <Link
      href="/"
      aria-label={messages.app.title}
      className={`-m-1 flex min-w-0 items-center gap-2 rounded-control p-1 ${FOCUS_RING}`}
    >
      <BrandLogo />
      <Badge tone="neutral">{messages.app.adminLabel}</Badge>
    </Link>
  );
}

function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const messages = useMessages();
  const active = activeNavHref(usePathname());
  return (
    <div className="flex flex-col gap-4">
      {NAV_GROUPS.map((group, index) => {
        const label = group.label?.(messages);
        const headingId = label ? `nav-group-${index}` : undefined;
        return (
          <div key={group.items[0]!.href} className="flex flex-col gap-1">
            {label && (
              <p id={headingId} className="slate px-2.5">
                {label}
              </p>
            )}
            <ul aria-labelledby={headingId} className="flex flex-col gap-0.5">
              {group.items.map((item) => {
                const isActive = item.href === active;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={isActive ? "page" : undefined}
                      className={`flex min-h-control items-center gap-2.5 rounded-control px-2.5 text-sm font-medium transition-colors ${FOCUS_RING} ${
                        isActive
                          ? "bg-primary-soft text-primary-ink"
                          : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
                      }`}
                    >
                      <Icon name={item.icon} className="size-4" />
                      {item.label(messages)}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

function AccountPanel({ me }: { me: MeRead }) {
  const messages = useMessages();
  const router = useRouter();
  const signOut = useSignOut();
  const { showToast } = useToast();
  return (
    <div className="flex flex-col gap-3">
      <a
        href={APP_URL}
        className={`flex min-h-control-lg items-center gap-2.5 rounded-control px-2.5 text-sm text-muted-strong hover:bg-surface-subtle hover:text-foreground ${FOCUS_RING}`}
      >
        <Icon name="film" className="size-4" />
        {messages.nav.openStudio}
      </a>
      <div className="flex flex-col gap-2 border-t border-divider pt-3">
        <div className="min-w-0 px-1">
          <p className="slate">{messages.userMenu.signedInAs}</p>
          <p className="truncate text-sm font-medium" title={me.email ?? undefined}>
            {me.email ?? me.display_name}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 px-1">
          <LanguageSwitcher />
          <ThemeSwitcher />
        </div>
        <Button
          size="sm"
          variant="ghost"
          className="justify-start"
          isLoading={signOut.isPending}
          onClick={() =>
            signOut.mutate(undefined, {
              onSuccess: () => router.replace("/sign-in"),
              onError: () =>
                showToast({
                  tone: "error",
                  message: messages.userMenu.signOutFailed,
                  duration: 6000,
                }),
            })
          }
        >
          {!signOut.isPending && <Icon name="logout" className="size-4" />}
          {signOut.isPending ? messages.userMenu.signingOut : messages.userMenu.signOut}
        </Button>
      </div>
      <p className="timecode px-2 text-2xs text-faint">{messages.app.version(APP_VERSION)}</p>
    </div>
  );
}

/**
 * The panel around every signed-in page: a sidebar at wide widths; at narrow widths a top
 * bar whose menu button opens the same navigation and account controls.
 */
export function AdminShell({ me, children }: { me: MeRead; children: ReactNode }) {
  const messages = useMessages();
  const pathname = usePathname();
  // The menu is open on the page it was opened on: going to another page closes it.
  const [openedOn, setOpenedOn] = useState<string | null>(null);
  const isMenuOpen = openedOn === pathname;
  const setIsMenuOpen = (open: boolean) => setOpenedOn(open ? pathname : null);
  const menuId = useId();

  useEffect(() => {
    if (!isMenuOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpenedOn(null);
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isMenuOpen]);

  return (
    <div className="flex min-h-full flex-1 flex-col lg:flex-row">
      <aside className="hidden w-60 shrink-0 flex-col justify-between gap-6 overflow-y-auto border-r border-divider bg-bar p-4 lg:sticky lg:top-0 lg:flex lg:h-dvh">
        <div className="flex flex-col gap-5">
          <Brand />
          <GlobalSearch />
          <nav aria-label={messages.nav.label}>
            <NavLinks />
          </nav>
        </div>
        <AccountPanel me={me} />
      </aside>

      <header className="sticky top-0 z-40 border-b border-divider bg-bar lg:hidden">
        <div className="flex h-14 items-center justify-between gap-3 px-4">
          <Brand />
          <div className="flex items-center gap-1">
            <GlobalSearch isCompact />
            <button
              type="button"
              aria-expanded={isMenuOpen}
              aria-controls={menuId}
              aria-label={isMenuOpen ? messages.nav.closeMenu : messages.nav.openMenu}
              onClick={() => setIsMenuOpen(!isMenuOpen)}
              className={`flex size-9 items-center justify-center rounded-control text-muted-strong hover:bg-surface-subtle hover:text-foreground ${FOCUS_RING}`}
            >
              <Icon name={isMenuOpen ? "close" : "menu"} className="size-5" />
            </button>
          </div>
        </div>
        <div
          id={menuId}
          hidden={!isMenuOpen}
          className="max-h-[calc(100dvh-3.5rem)] overflow-y-auto border-t border-divider px-4 py-4"
        >
          <nav aria-label={messages.nav.label} className="mb-4">
            <NavLinks onNavigate={() => setIsMenuOpen(false)} />
          </nav>
          <AccountPanel me={me} />
        </div>
      </header>

      <main
        id="main"
        tabIndex={-1}
        className="mx-auto flex w-full max-w-7xl min-w-0 flex-1 flex-col gap-6 px-4 py-6 focus:outline-none sm:px-6 lg:px-8 lg:py-8"
      >
        <SpendAlertBanner />
        {children}
      </main>
    </div>
  );
}
