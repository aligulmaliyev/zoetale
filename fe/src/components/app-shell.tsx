"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";

import { BrandLink, BrandMark } from "@/components/brand";
import { CommandPalette } from "@/components/command-palette";
import { CreditsButton, InsufficientCreditsDialog } from "@/components/credits-chip";
import { GiftOffer } from "@/components/gifts";
import { NotificationBell, NotificationPopup } from "@/components/inbox";
import { PlatformBanners } from "@/components/platform-banners";
import { DensitySwitcher } from "@/components/density-switcher";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ActiveJobList, RecentJobList } from "@/components/running-jobs-list";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { Button, buttonClasses, FOCUS_RING } from "@/components/ui/button";
import { Icon, type IconName } from "@/components/ui/icon";
import { useAccountJobs } from "@/hooks/use-activity";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { usePopover } from "@/hooks/use-popover";
import { useSignOut } from "@/hooks/use-auth";
import { useProject, useReviewQueue } from "@/hooks/use-project";
import { useSeries } from "@/hooks/use-series";
import { useMessages } from "@/i18n/locale-provider";
import type { MeRead } from "@/lib/api-client";
import { adminPanelUrl, APP_VERSION } from "@/lib/site";
import { routes, STUDIO_PATTERNS } from "@/lib/routes";

interface AppShellProps {
  me: MeRead;
  children: ReactNode;
}

export interface NavItem {
  href: string;
  label: string;
  icon: IconName;
  isActive: (pathname: string) => boolean;
}

const PROJECT_PATH = STUDIO_PATTERNS.project;
const SERIES_PATH = STUDIO_PATTERNS.series;
const SERIES_PLACE_PATH = STUDIO_PATTERNS.seriesLocationsOrMusic;
const SERIES_LOCATIONS_PATH = STUDIO_PATTERNS.seriesLocations;
const SERIES_MUSIC_PATH = STUDIO_PATTERNS.seriesMusic;

function useNavItems(): NavItem[] {
  const messages = useMessages();
  return [
    {
      href: routes.home,
      label: messages.nav.home,
      icon: "home",
      isActive: (path) => path === routes.home,
    },
    {
      href: routes.projects,
      label: messages.nav.projects,
      icon: "film",
      isActive: (path) => path.startsWith(routes.projects),
    },
    {
      href: routes.allSeries,
      label: messages.nav.series,
      icon: "layers",
      isActive: (path) => path.startsWith(routes.allSeries) && !SERIES_PLACE_PATH.test(path),
    },
    {
      href: routes.characters,
      label: messages.nav.characters,
      icon: "users",
      isActive: (path) => path.startsWith(routes.characters),
    },
    {
      href: routes.locations,
      label: messages.nav.locations,
      icon: "pin",
      isActive: (path) => path === routes.locations || SERIES_LOCATIONS_PATH.test(path),
    },
    {
      href: routes.music,
      label: messages.nav.music,
      icon: "music",
      isActive: (path) => path === routes.music || SERIES_MUSIC_PATH.test(path),
    },
    {
      href: routes.review,
      label: messages.nav.reviewQueue,
      icon: "review",
      isActive: (path) => path === routes.review,
    },
  ];
}

/** The page's name in the top bar: a project's or series' own title inside it. */
function useShellTitle(pathname: string): string {
  const messages = useMessages();
  const projectId = pathname.match(PROJECT_PATH)?.[1] ?? null;
  const seriesId = pathname.match(SERIES_PATH)?.[1] ?? null;
  const project = useProject(projectId ?? "", { enabled: projectId !== null });
  const series = useSeries(seriesId);
  if (projectId) {
    return project.data?.title ?? "";
  }
  if (seriesId) {
    return series.data?.title ?? "";
  }
  const titles: [string, string][] = [
    [routes.home, messages.nav.home],
    [routes.newProject, messages.nav.newVideo],
    [routes.projects, messages.nav.projects],
    [routes.newSeries, messages.nav.newSeries],
    [routes.allSeries, messages.nav.series],
    [routes.characters, messages.nav.characters],
    [routes.locations, messages.nav.locations],
    [routes.music, messages.nav.music],
    [routes.review, messages.nav.reviewQueue],
    [routes.account, messages.nav.account],
    [routes.billing, messages.nav.account],
  ];
  // The studio's home matches exactly; every other section matches its pages too.
  return (
    titles.find(([prefix]) =>
      prefix === routes.home ? pathname === prefix : pathname.startsWith(prefix),
    )?.[1] ?? ""
  );
}

/**
 * The studio frame: a 48 px icon rail and a 40 px top bar on wide screens, the top bar with a
 * drawer on narrow ones, and ⌘K for commands. Pages render their own `<main>`.
 */
export function AppShell({ me, children }: AppShellProps) {
  const pathname = usePathname();
  const items = useNavItems();
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [isPaletteOpen, setIsPaletteOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  // A new page closes the drawer.
  const [drawerPath, setDrawerPath] = useState(pathname);
  if (drawerPath !== pathname) {
    setDrawerPath(pathname);
    setIsDrawerOpen(false);
  }

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setIsPaletteOpen((open) => !open);
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, []);

  return (
    <div className="flex min-h-full flex-1 flex-col [--banner-height:0px] lg:pl-12">
      <Rail me={me} items={items} pathname={pathname} />

      <TopBar
        pathname={pathname}
        menuButtonRef={menuButtonRef}
        isDrawerOpen={isDrawerOpen}
        onOpenDrawer={() => setIsDrawerOpen(true)}
        onOpenPalette={() => setIsPaletteOpen(true)}
      />

      <MobileDrawer
        isOpen={isDrawerOpen}
        onClose={() => {
          setIsDrawerOpen(false);
          menuButtonRef.current?.focus();
        }}
      >
        <DrawerContent me={me} items={items} pathname={pathname} />
      </MobileDrawer>

      {isPaletteOpen && <CommandPalette items={items} onClose={() => setIsPaletteOpen(false)} />}

      <InsufficientCreditsDialog />
      {/* M47: the launch gift's pop-up, and `?gift=CODE` (reads the search params). */}
      <Suspense fallback={null}>
        <GiftOffer />
      </Suspense>
      {/* M51: a notification marked as a pop-up, once, never over another dialog. */}
      <NotificationPopup />
      <PlatformBanners />
      {children}
    </div>
  );
}

/** The 48 px icon rail of wide screens: every section, the review queue with a dot while
 * something waits, and the settings at the bottom. */
function Rail({ me, items, pathname }: { me: MeRead; items: NavItem[]; pathname: string }) {
  const messages = useMessages();
  const reviewQueue = useReviewQueue();
  const waiting = (reviewQueue.data ?? []).reduce((sum, project) => sum + project.review_count, 0);
  const adminUrl = adminPanelUrl(me.role);
  return (
    <nav
      aria-label={messages.common.primaryNavigation}
      className="fixed inset-y-0 left-0 z-30 hidden w-12 flex-col items-center gap-1 border-r border-divider bg-bar py-2 lg:flex"
    >
      <Link
        href={routes.home}
        aria-label={messages.app.name}
        className={`mb-3 flex rounded-control ${FOCUS_RING}`}
      >
        <BrandMark className="size-6.5" />
      </Link>
      {items.map((item) => {
        const isReview = item.href === routes.review;
        return (
          <RailLink
            key={item.href}
            href={item.href}
            label={isReview && waiting > 0 ? messages.nav.reviewQueueWaiting(waiting) : item.label}
            tooltip={item.label}
            icon={item.icon}
            isActive={item.isActive(pathname)}
            hasDot={isReview && waiting > 0}
          />
        );
      })}
      <div className="mt-auto flex flex-col items-center gap-1">
        {adminUrl && (
          <a
            href={adminUrl}
            aria-label={messages.nav.adminPanel}
            className={`${RAIL_BUTTON} ${FOCUS_RING} text-muted hover:bg-surface-raised hover:text-foreground`}
          >
            <Icon name="lock" className="size-4.5" />
            <Tooltip text={messages.nav.adminPanel} />
          </a>
        )}
        <SettingsMenu me={me} pathname={pathname} />
      </div>
    </nav>
  );
}

const RAIL_BUTTON =
  "group relative flex size-9 items-center justify-center rounded-[8px] transition-colors";

function Tooltip({ text }: { text: string }) {
  return (
    <span
      aria-hidden="true"
      className="pointer-events-none absolute top-1/2 left-full z-50 ml-2 -translate-y-1/2 rounded-control border border-border-strong bg-surface-raised px-2 py-1 text-xs whitespace-nowrap text-foreground opacity-0 shadow-mid transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
    >
      {text}
    </span>
  );
}

function RailLink({
  href,
  label,
  tooltip,
  icon,
  isActive,
  hasDot,
}: {
  href: string;
  label: string;
  tooltip: string;
  icon: IconName;
  isActive: boolean;
  hasDot: boolean;
}) {
  return (
    <Link
      href={href}
      aria-label={label}
      aria-current={isActive ? "page" : undefined}
      className={`${RAIL_BUTTON} ${FOCUS_RING} ${
        isActive
          ? "bg-surface-raised text-foreground"
          : "text-muted hover:bg-surface-raised hover:text-foreground"
      }`}
    >
      <Icon name={icon} className="size-4.5" />
      {hasDot && (
        <span
          aria-hidden="true"
          className="absolute top-1 right-1 size-[7px] rounded-pill bg-accent"
        />
      )}
      <Tooltip text={tooltip} />
    </Link>
  );
}

function TopBar({
  pathname,
  menuButtonRef,
  isDrawerOpen,
  onOpenDrawer,
  onOpenPalette,
}: {
  pathname: string;
  menuButtonRef: React.RefObject<HTMLButtonElement | null>;
  isDrawerOpen: boolean;
  onOpenDrawer: () => void;
  onOpenPalette: () => void;
}) {
  const messages = useMessages();
  const title = useShellTitle(pathname);
  const [shortcut, setShortcut] = useState<string | null>(null);
  useEffect(() => {
    // After hydration: the server cannot know the platform.
    const isMac = /mac|iphone|ipad/i.test(navigator.userAgent);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read once from the browser
    setShortcut(isMac ? messages.shell.searchShortcutMac : messages.shell.searchShortcutOther);
  }, [messages]);

  return (
    <header className="sticky top-0 z-20 flex h-10 shrink-0 items-center gap-2 border-b border-divider bg-background px-2 sm:gap-3 sm:px-4">
      <button
        ref={menuButtonRef}
        type="button"
        aria-expanded={isDrawerOpen}
        aria-controls="mobile-navigation"
        aria-label={messages.auth.openMenu}
        onClick={onOpenDrawer}
        className={`flex size-8 shrink-0 items-center justify-center rounded-control text-foreground hover:bg-surface-raised lg:hidden ${FOCUS_RING}`}
      >
        <Icon name="menu" className="size-4.5" />
      </button>
      <Link
        href={routes.home}
        aria-label={messages.app.name}
        className={`flex rounded-control lg:hidden ${FOCUS_RING}`}
      >
        <BrandMark className="size-6" />
      </Link>
      <span className="min-w-0 truncate text-sm font-semibold">{title}</span>

      <button
        type="button"
        onClick={onOpenPalette}
        aria-label={messages.shell.search}
        className={`ml-2 hidden h-7 max-w-[380px] flex-1 items-center gap-2 rounded-control border border-border bg-surface-subtle px-3 text-left text-xs text-muted hover:border-border-strong md:flex ${FOCUS_RING}`}
      >
        <Icon name="search" className="size-3.5" />
        <span className="min-w-0 flex-1 truncate">{messages.shell.search}</span>
        {shortcut && (
          <kbd className="timecode rounded-[4px] border border-border-strong px-2 text-[10.5px] leading-4">
            {shortcut}
          </kbd>
        )}
      </button>

      <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-2">
        <button
          type="button"
          onClick={onOpenPalette}
          aria-label={messages.shell.search}
          className={`flex size-7 items-center justify-center rounded-control text-muted hover:bg-surface-raised hover:text-foreground md:hidden ${FOCUS_RING}`}
        >
          <Icon name="search" className="size-4" />
        </button>
        <RunningJobsButton pathname={pathname} />
        <NotificationBell pathname={pathname} />
        <CreditsButton pathname={pathname} />
        <Link href={routes.newProject} className={`${buttonClasses("primary", "sm")} min-h-7`}>
          <Icon name="plus" className="size-3.5" />
          <span className="hidden sm:inline">{messages.nav.newVideo}</span>
          <span className="sr-only sm:hidden">{messages.nav.newVideo}</span>
        </Link>
      </div>
    </header>
  );
}

const BAR_BUTTON = `flex h-7 items-center gap-2 rounded-control border border-border-strong bg-surface-subtle px-3 text-xs font-medium whitespace-nowrap text-foreground hover:bg-surface-raised ${FOCUS_RING}`;

const POPOVER_PANEL =
  "absolute top-full right-0 z-40 mt-2 flex w-80 max-w-[calc(100vw-1rem)] flex-col gap-3 rounded-card border border-border-strong bg-surface p-3 shadow-high";

function RunningJobsButton({ pathname }: { pathname: string }) {
  const messages = useMessages();
  const { active, recent } = useAccountJobs();
  const { isOpen, setIsOpen, containerRef, buttonRef } = usePopover(pathname);
  const count = active.length;
  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={messages.shell.jobsTitle}
        onClick={() => setIsOpen((open) => !open)}
        className={BAR_BUTTON}
      >
        <span
          aria-hidden="true"
          className={`size-[7px] rounded-pill ${count > 0 ? "bg-info motion-safe:animate-tally" : "bg-faint"}`}
        />
        <span className={count > 0 ? "" : "text-muted"}>
          {count > 0 ? messages.shell.running(count) : messages.shell.nothingRunning}
        </span>
      </button>
      {isOpen && (
        <div
          role="dialog"
          aria-label={messages.shell.jobsTitle}
          className={`${POPOVER_PANEL} max-h-[min(36rem,calc(100vh-4rem))] overflow-y-auto sm:w-96`}
        >
          <section aria-labelledby="tray-active" className="flex flex-col gap-2">
            <h2 id="tray-active" className="text-xs font-medium text-muted">
              {messages.accountJobs.activeTitle}
            </h2>
            <ActiveJobList jobs={active} />
          </section>
          <section
            aria-labelledby="tray-recent"
            className="flex flex-col gap-1 border-t border-divider pt-3"
          >
            <h2 id="tray-recent" className="text-xs font-medium text-muted">
              {messages.accountJobs.recentTitle}
            </h2>
            <RecentJobList jobs={recent} />
          </section>
          <p className="text-2xs text-faint">{messages.accountJobs.noCancel}</p>
        </div>
      )}
    </div>
  );
}

/** Theme, density, and language, and the account: the rail's gear on wide screens, the
 * bottom of the drawer on narrow ones. */
function SettingsPanel({
  me,
  hasAdminLink = true,
  onNavigate,
}: {
  me: MeRead;
  /** The drawer lists the admin panel with its sections instead. */
  hasAdminLink?: boolean;
  onNavigate?: () => void;
}) {
  const messages = useMessages();
  const router = useRouter();
  const adminUrl = hasAdminLink ? adminPanelUrl(me.role) : null;
  const signOut = useSignOut();
  const name = me.display_name || me.email || "";

  function handleSignOut(everywhere: boolean) {
    signOut.mutate(everywhere, { onSuccess: () => router.replace("/") });
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <UserAvatar me={me} className="size-7 text-xs" />
        <span className="flex min-w-0 flex-col">
          <span className="text-2xs text-muted">{messages.shell.signedInAs}</span>
          <span className="truncate text-xs font-medium">{name}</span>
        </span>
      </div>
      <dl className="flex flex-col gap-2 border-y border-divider py-3">
        <SettingRow label={messages.theme.label}>
          <ThemeSwitcher />
        </SettingRow>
        <SettingRow label={messages.density.label}>
          <DensitySwitcher />
        </SettingRow>
        <SettingRow label={messages.locale.label}>
          <LanguageSwitcher />
        </SettingRow>
      </dl>
      <div className="flex flex-col gap-0.5">
        <Link
          href={routes.account}
          onClick={onNavigate}
          className={`${buttonClasses("ghost", "sm")} justify-start`}
        >
          <Icon name="user" className="size-3.5" />
          <span className="flex-1 text-left">{messages.auth.account}</span>
        </Link>
        {adminUrl && (
          <a href={adminUrl} className={`${buttonClasses("ghost", "sm")} justify-start`}>
            <Icon name="lock" className="size-3.5" />
            {messages.nav.adminPanel}
          </a>
        )}
        <Button
          variant="ghost"
          size="sm"
          className="justify-start"
          onClick={() => handleSignOut(false)}
          isLoading={signOut.isPending && signOut.variables === false}
        >
          <Icon name="logout" className="size-3.5" />
          {messages.auth.signOut}
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="justify-start"
          title={messages.auth.signOutEverywhereHint}
          onClick={() => handleSignOut(true)}
          isLoading={signOut.isPending && signOut.variables === true}
        >
          <Icon name="logout" className="size-3.5" />
          {messages.auth.signOutEverywhere}
        </Button>
      </div>
      <p className="timecode border-t border-divider px-2 pt-2 text-2xs text-faint">
        {messages.app.version(APP_VERSION)}
      </p>
    </div>
  );
}

function SettingRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-xs text-muted-strong">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** The signed-in user's Google picture, or the first letter of their name in a circle. */
function UserAvatar({ me, className }: { me: MeRead; className: string }) {
  const initial = (me.display_name || me.email || "?").slice(0, 1).toUpperCase();
  return me.avatar_url ? (
    // A Google profile picture (outside the app's media; no optimisation needed).
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={me.avatar_url}
      alt=""
      className={`${className} rounded-pill object-cover`}
      referrerPolicy="no-referrer"
    />
  ) : (
    <span
      aria-hidden="true"
      className={`${className} flex items-center justify-center rounded-pill bg-surface-raised font-semibold text-foreground`}
    >
      {initial}
    </span>
  );
}

function SettingsMenu({ me, pathname }: { me: MeRead; pathname: string }) {
  const messages = useMessages();
  const { isOpen, setIsOpen, containerRef, buttonRef } = usePopover(pathname);
  return (
    <div ref={containerRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        aria-label={messages.nav.accountMenu}
        onClick={() => setIsOpen((open) => !open)}
        className={`${RAIL_BUTTON} ${FOCUS_RING} ${
          isOpen || pathname === routes.account
            ? "bg-surface-raised text-foreground"
            : "text-muted hover:bg-surface-raised hover:text-foreground"
        }`}
      >
        <UserAvatar me={me} className="size-6.5 text-2xs" />
        {!isOpen && <Tooltip text={messages.nav.accountMenu} />}
      </button>
      {isOpen && (
        <div
          role="dialog"
          aria-label={messages.shell.settingsTitle}
          className="absolute bottom-0 left-full z-40 ml-2 w-72 rounded-card border border-border-strong bg-surface p-3 shadow-high"
        >
          <SettingsPanel me={me} onNavigate={() => setIsOpen(false)} />
        </div>
      )}
    </div>
  );
}

/** The drawer of narrow screens: what the rail and the top bar hold, with their names. */
function DrawerContent({
  me,
  items,
  pathname,
}: {
  me: MeRead;
  items: NavItem[];
  pathname: string;
}) {
  const messages = useMessages();
  const adminUrl = adminPanelUrl(me.role);
  return (
    <div className="flex h-full flex-col gap-4 overflow-y-auto px-3 py-3">
      <div className="px-1 pt-0.5 pr-10">
        <BrandLink name={messages.app.name} />
      </div>
      <div className="flex flex-col gap-1">
        <Link
          href={routes.newProject}
          className={`${buttonClasses("primary", "md")} w-full justify-start`}
        >
          <Icon name="plus" className="size-4" />
          {messages.nav.newVideo}
        </Link>
        <Link
          href={routes.newSeries}
          className={`${buttonClasses("ghost", "md")} w-full justify-start`}
        >
          <Icon name="layers" className="size-4" />
          {messages.nav.newSeries}
        </Link>
      </div>
      <nav aria-label={messages.common.primaryNavigation}>
        <ul className="flex flex-col gap-0.5">
          {items.map((item) => {
            const isActive = item.isActive(pathname);
            return (
              <li key={item.href}>
                <Link
                  href={item.href}
                  aria-current={isActive ? "page" : undefined}
                  className={`flex min-h-9 items-center gap-3 rounded-control px-3 text-sm font-medium ${FOCUS_RING} ${
                    isActive
                      ? "bg-surface-raised text-foreground"
                      : "text-muted-strong hover:bg-surface-subtle hover:text-foreground"
                  }`}
                >
                  <Icon name={item.icon} className="size-4" />
                  {item.label}
                </Link>
              </li>
            );
          })}
          {adminUrl && (
            <li>
              <a
                href={adminUrl}
                className={`flex min-h-9 items-center gap-3 rounded-control px-3 text-sm font-medium text-muted-strong hover:bg-surface-subtle hover:text-foreground ${FOCUS_RING}`}
              >
                <Icon name="lock" className="size-4" />
                {messages.nav.adminPanel}
              </a>
            </li>
          )}
        </ul>
      </nav>
      <div className="mt-auto border-t border-divider pt-3">
        <SettingsPanel me={me} hasAdminLink={false} />
      </div>
    </div>
  );
}

function MobileDrawer({
  isOpen,
  onClose,
  children,
}: {
  isOpen: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const messages = useMessages();
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  useModalFocus({ isOpen, containerRef: panelRef, initialFocusRef: closeRef, onEscape: onClose });

  if (!isOpen) {
    return null;
  }
  return (
    <div className="fixed inset-0 z-40 lg:hidden">
      <div
        aria-hidden="true"
        className="absolute inset-0 bg-overlay/60 backdrop-blur-sm"
        onClick={onClose}
      />
      <div
        ref={panelRef}
        id="mobile-navigation"
        role="dialog"
        aria-modal="true"
        aria-label={messages.common.primaryNavigation}
        className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r border-divider bg-panel shadow-high"
      >
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          aria-label={messages.auth.closeMenu}
          className={`absolute top-2.5 right-2.5 z-10 flex size-8 items-center justify-center rounded-control text-muted-strong hover:bg-surface-subtle hover:text-foreground ${FOCUS_RING}`}
        >
          <Icon name="close" className="size-4.5" />
        </button>
        {children}
      </div>
    </div>
  );
}
