"use client";

import { useEffect, useRef } from "react";

import type { IconName } from "@/components/ui/icon";

/** "actions": what the page can do now; "project": where to go within the project. */
export type PageCommandGroup = "actions" | "project";

export interface PageCommand {
  /** Unique within the page (the same action offered twice is listed once). */
  id: string;
  group: PageCommandGroup;
  label: string;
  icon: IconName;
  /** At the row's end: the price a paid action costs, or a short excerpt. */
  detail?: { kind: "price" | "text"; text: string };
  run: () => void;
}

const sources = new Map<symbol, () => readonly PageCommand[]>();

/** The commands of the pages on screen (read when the palette opens). */
export function pageCommands(): PageCommand[] {
  const seen = new Set<string>();
  return [...sources.values()]
    .flatMap((read) => read())
    .filter((command) => !seen.has(command.id) && Boolean(seen.add(command.id)));
}

/**
 * Offers a page's actions to the ⌘K palette while the page is mounted. The palette runs the
 * page's own handlers, so a paid action opens the same price confirmation as its button.
 */
export function usePageCommands(commands: readonly PageCommand[]) {
  const latest = useRef(commands);
  useEffect(() => {
    latest.current = commands;
  });
  useEffect(() => {
    const key = Symbol("page-commands");
    sources.set(key, () => latest.current);
    return () => {
      sources.delete(key);
    };
  }, []);
}
