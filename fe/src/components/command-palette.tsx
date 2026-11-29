"use client";

import { useRouter } from "next/navigation";
import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { useDensity } from "@/components/density-provider";
import { useTheme } from "@/components/theme-provider";
import { Icon, type IconName } from "@/components/ui/icon";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { pageCommands, type PageCommand } from "@/hooks/use-page-commands";
import { useProjects } from "@/hooks/use-project";
import { useLocale, useMessages } from "@/i18n/locale-provider";
import { LOCALE_NAMES, LOCALES } from "@/i18n/locales";
import { DENSITIES } from "@/lib/density";
import { THEMES } from "@/lib/theme";

import type { NavItem } from "@/components/app-shell";
import { routes } from "@/lib/routes";

const RECENT_PROJECT_COUNT = 6;

interface Command {
  id: string;
  group: string;
  label: string;
  icon: IconName;
  detail?: PageCommand["detail"];
  run: () => void;
}

const GROUP_ORDER: Record<PageCommand["group"], number> = { actions: 0, project: 1 };

/** ⌘K: what the page on screen can do (its actions, the project's stages and scenes), every
 * page of the studio, "New video", the latest projects, and the appearance and language
 * settings, filtered as you type. */
export function CommandPalette({ items, onClose }: { items: NavItem[]; onClose: () => void }) {
  const messages = useMessages();
  const { locale, setLocale } = useLocale();
  // The page's own commands, as they are when the palette opens.
  const [registered] = useState(pageCommands);
  const router = useRouter();
  const { setTheme } = useTheme();
  const { setDensity } = useDensity();
  const projects = useProjects();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();
  useModalFocus({
    isOpen: true,
    containerRef: dialogRef,
    initialFocusRef: inputRef,
    onEscape: onClose,
  });

  const commands = useMemo<Command[]>(() => {
    const groups = messages.commands.groups;
    const go = (href: string) => () => router.push(href);
    const recent = [...(projects.data ?? [])]
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .slice(0, RECENT_PROJECT_COUNT);
    return [
      // Every page's actions first, then where to go in the project (pages register in
      // mount order, so the groups would otherwise repeat).
      ...[...registered]
        .sort((a, b) => GROUP_ORDER[a.group] - GROUP_ORDER[b.group])
        .map((command) => ({
          ...command,
          group: command.group === "actions" ? groups.actions : groups.project,
        })),
      ...items.map((item) => ({
        id: `go:${item.href}`,
        group: groups.go,
        label: item.label,
        icon: item.icon,
        run: go(item.href),
      })),
      {
        id: "new-video",
        group: groups.create,
        label: messages.nav.newVideo,
        icon: "plus" as const,
        run: go(routes.newProject),
      },
      {
        id: "new-series",
        group: groups.create,
        label: messages.nav.newSeries,
        icon: "layers" as const,
        run: go(routes.newSeries),
      },
      ...recent.map((project) => ({
        id: `project:${project.id}`,
        group: groups.recent,
        label: project.title,
        icon: "film" as const,
        run: go(
          routes.project(project.id).page(project.stage === "completed" ? "render" : project.stage),
        ),
      })),
      ...THEMES.map((theme) => ({
        id: `theme:${theme}`,
        group: groups.appearance,
        label: messages.commands.themeTo(messages.theme[theme]),
        icon: (theme === "dark" ? "moon" : theme === "light" ? "sun" : "monitor") as IconName,
        run: () => setTheme(theme),
      })),
      ...DENSITIES.map((density) => ({
        id: `density:${density}`,
        group: groups.appearance,
        label: messages.commands.densityTo(messages.density[density]),
        icon: "sliders" as const,
        run: () => setDensity(density),
      })),
      ...LOCALES.filter((code) => code !== locale).map((code) => ({
        id: `locale:${code}`,
        group: groups.appearance,
        label: messages.commands.languageTo(LOCALE_NAMES[code]),
        icon: "globe" as const,
        run: () => setLocale(code),
      })),
    ];
  }, [registered, items, messages, projects.data, router, setTheme, setDensity, locale, setLocale]);

  const needle = query.trim().toLocaleLowerCase(locale);
  const matches = needle
    ? commands.filter((command) =>
        `${command.label} ${command.detail?.kind === "text" ? command.detail.text : ""}`
          .toLocaleLowerCase(locale)
          .includes(needle),
      )
    : commands;
  const active = Math.min(activeIndex, Math.max(matches.length - 1, 0));

  function runCommand(command: Command) {
    onClose();
    command.run();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActiveIndex((active + step + matches.length) % Math.max(matches.length, 1));
    } else if (event.key === "Enter" && matches[active]) {
      event.preventDefault();
      runCommand(matches[active]);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[12vh]">
      <div aria-hidden="true" className="absolute inset-0 bg-overlay/55" onClick={onClose} />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={messages.commands.label}
        className="relative flex max-h-[70vh] w-full max-w-xl flex-col overflow-hidden rounded-card border border-border-strong bg-surface shadow-high"
      >
        <div className="flex h-11 items-center gap-3 border-b border-divider px-3">
          <Icon name="search" className="size-4 text-muted" />
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={matches[active] ? `${listId}-${matches[active].id}` : undefined}
            aria-label={messages.commands.placeholder}
            placeholder={messages.commands.placeholder}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={handleKeyDown}
            className="min-w-0 flex-1 bg-transparent text-sm text-foreground outline-none placeholder:text-muted"
          />
        </div>
        <ul
          id={listId}
          role="listbox"
          aria-label={messages.commands.label}
          className="overflow-y-auto p-2"
        >
          {matches.length === 0 && (
            <li className="px-3 py-3 text-xs text-muted">{messages.commands.empty}</li>
          )}
          {matches.map((command, index) => {
            const isFirstOfGroup = index === 0 || matches[index - 1].group !== command.group;
            return (
              <li key={command.id} role="presentation">
                {isFirstOfGroup && (
                  <p aria-hidden="true" className="slate px-3 pt-2 pb-1">
                    {command.group}
                  </p>
                )}
                <div
                  id={`${listId}-${command.id}`}
                  role="option"
                  aria-selected={index === active}
                  onPointerMove={() => setActiveIndex(index)}
                  onClick={() => runCommand(command)}
                  className={`flex h-8 cursor-pointer items-center gap-3 rounded-control px-3 text-sm ${
                    index === active ? "bg-surface-raised text-foreground" : "text-muted-strong"
                  }`}
                >
                  <Icon name={command.icon} className="size-3.5 shrink-0 text-muted" />
                  <span className="min-w-0 shrink-0 truncate">{command.label}</span>
                  {command.detail && (
                    <span
                      className={`ml-auto min-w-0 truncate text-xs ${
                        command.detail.kind === "price"
                          ? "timecode shrink-0 text-muted-strong"
                          : "text-faint"
                      }`}
                    >
                      {command.detail.text}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        <p className="border-t border-divider px-3 py-2 text-2xs text-faint">
          {messages.commands.hint}
        </p>
      </div>
    </div>
  );
}
