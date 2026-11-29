"use client";

import { useEffect, useRef } from "react";

/** Keys typed into a field are text, not shortcuts. */
export function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return (
    target.isContentEditable ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) ||
    target.closest("[role='dialog'], [role='alertdialog']") !== null
  );
}

function sceneCards(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>("[data-scene-card]")];
}

function currentCard(): HTMLElement | null {
  const active = document.activeElement;
  return active instanceof HTMLElement ? active.closest<HTMLElement>("[data-scene-card]") : null;
}

/** Moves focus to the next (or previous) scene card and brings it into view. */
export function focusSiblingCard(direction: 1 | -1): void {
  const cards = sceneCards();
  if (cards.length === 0) {
    return;
  }
  const index = cards.indexOf(currentCard() as HTMLElement);
  const next =
    index === -1
      ? direction === 1
        ? 0
        : cards.length - 1
      : Math.min(Math.max(index + direction, 0), cards.length - 1);
  cards[next].focus({ preventScroll: true });
  cards[next].scrollIntoView({ block: "center", behavior: "smooth" });
}

/** Clicks the focused scene's approve action (a whole scene's first), if it is enabled. */
export function approveFocusedCard(): boolean {
  const card = currentCard();
  const button =
    card?.querySelector<HTMLButtonElement>('[data-shortcut="approve-all"]:not(:disabled)') ??
    card?.querySelector<HTMLButtonElement>('[data-shortcut="approve"]:not(:disabled)');
  if (!button) {
    return false;
  }
  button.click();
  return true;
}

/**
 * Review from the keyboard on a stage page: J / K move between scenes, A approves the
 * focused scene's item, ? shows the list. Nothing that costs money has a shortcut.
 */
export function useReviewShortcuts({ onHelp }: { onHelp: () => void }) {
  const onHelpRef = useRef(onHelp);
  useEffect(() => {
    onHelpRef.current = onHelp;
  });

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (
        event.defaultPrevented ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        isTyping(event.target)
      ) {
        return;
      }
      switch (event.key) {
        case "j":
        case "J":
          event.preventDefault();
          focusSiblingCard(1);
          break;
        case "k":
        case "K":
          event.preventDefault();
          focusSiblingCard(-1);
          break;
        case "a":
        case "A":
          if (approveFocusedCard()) {
            event.preventDefault();
          }
          break;
        case "?":
          event.preventDefault();
          onHelpRef.current();
          break;
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, []);
}
