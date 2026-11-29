"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { Badge } from "@/components/ui/badge";
import { FOCUS_RING } from "@/components/ui/button";
import { INPUT_CLASSES } from "@/components/ui/field";
import { Icon } from "@/components/ui/icon";
import { Spinner } from "@/components/ui/spinner";
import { useSearch } from "@/hooks/use-admin-ops";
import { useModalFocus } from "@/hooks/use-modal-focus";
import { useMessages } from "@/i18n/locale-provider";
import type { SearchHit } from "@/lib/admin-ops";

const SEARCH_DELAY_MS = 250;

/** Where a hit leads: a user's page, a project's read-only view, a series' owner, or the
 * payment's owner (the panel has no series or payment pages of their own). */
export function hitHref(hit: SearchHit): string {
  if (hit.kind === "user") return `/users/${hit.id}`;
  if (hit.kind === "project") return `/projects/${hit.id}`;
  if (hit.kind === "transaction") {
    return `/transactions?email=${encodeURIComponent(hit.subtitle)}`;
  }
  return hit.user_id ? `/users/${hit.user_id}` : "/users";
}

/** M43: one search over users, projects, series, and payments: a dialog with a combobox,
 * opened by the button or ⌘K / Ctrl+K. */
export function GlobalSearch({ isCompact = false }: { isCompact?: boolean }) {
  const messages = useMessages();
  const text = messages.ops.search;
  const router = useRouter();
  const [isOpen, setIsOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();
  const titleId = useId();
  const search = useSearch(query);
  const hits = query.trim().length >= 2 ? (search.data?.hits ?? []) : [];

  useModalFocus({
    isOpen,
    containerRef: dialogRef,
    initialFocusRef: inputRef,
    onEscape: () => setIsOpen(false),
  });

  // ⌘K / Ctrl+K opens it from anywhere; only the wide sidebar's copy listens, so it opens once.
  useEffect(() => {
    if (isCompact) return;
    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setIsOpen(true);
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [isCompact]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(draft.trim());
      setActiveIndex(0);
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [draft]);

  function open(hit: SearchHit) {
    setIsOpen(false);
    setDraft("");
    router.push(hitHref(hit));
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((index) => Math.min(hits.length - 1, index + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((index) => Math.max(0, index - 1));
    } else if (event.key === "Enter" && hits[activeIndex]) {
      event.preventDefault();
      open(hits[activeIndex]);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        aria-label={text.label}
        className={
          isCompact
            ? `flex size-9 items-center justify-center rounded-control text-muted-strong hover:bg-surface-subtle hover:text-foreground ${FOCUS_RING}`
            : `flex min-h-control-lg w-full items-center gap-2 rounded-control border border-border bg-surface px-2.5 text-sm text-muted hover:border-border-strong ${FOCUS_RING}`
        }
      >
        <Icon name="search" className={isCompact ? "size-5" : "size-4"} />
        {!isCompact && (
          <>
            <span className="flex-1 text-left">{text.open}</span>
            <kbd className="timecode text-2xs text-faint">{text.shortcut}</kbd>
          </>
        )}
      </button>
      {isOpen && (
        <div className="fixed inset-0 z-50 flex items-start justify-center p-4 pt-[12vh]">
          <div
            aria-hidden="true"
            className="absolute inset-0 bg-overlay/60 backdrop-blur-sm"
            onClick={() => setIsOpen(false)}
          />
          <div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            className="relative flex w-full max-w-lg flex-col gap-3 rounded-card border border-border-strong/60 bg-surface p-4 shadow-high"
          >
            <h2 id={titleId} className="sr-only">
              {text.label}
            </h2>
            <div className="relative">
              <Icon
                name="search"
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted"
              />
              <input
                ref={inputRef}
                type="search"
                role="combobox"
                aria-expanded={hits.length > 0}
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={hits[activeIndex] ? `${listId}-${activeIndex}` : undefined}
                aria-label={text.label}
                placeholder={text.placeholder}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleKeyDown}
                className={`${INPUT_CLASSES} pl-9`}
              />
              {search.isFetching && (
                <Spinner className="absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted" />
              )}
            </div>
            {query.length < 2 ? (
              <p className="px-1 text-sm text-muted">{text.hint}</p>
            ) : hits.length === 0 && !search.isFetching ? (
              <p className="px-1 text-sm text-muted">{text.empty}</p>
            ) : (
              <ul id={listId} role="listbox" aria-label={text.label} className="flex flex-col">
                {hits.map((hit, index) => (
                  <li
                    key={`${hit.kind}-${hit.id}`}
                    id={`${listId}-${index}`}
                    role="option"
                    aria-selected={index === activeIndex}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => open(hit)}
                    className={`flex cursor-pointer items-center gap-3 rounded-control px-2 py-2 text-sm ${
                      index === activeIndex ? "bg-primary-soft text-primary-ink" : ""
                    }`}
                  >
                    <Badge tone="neutral">{text.kinds[hit.kind]}</Badge>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{hit.title}</span>
                      {hit.subtitle && (
                        <span className="block truncate text-xs text-muted">{hit.subtitle}</span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </>
  );
}
