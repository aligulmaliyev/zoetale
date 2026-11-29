"use client";

import { useEffect, type RefObject } from "react";

/**
 * M44: the fallback of `.reveal` (globals.css) for browsers without scroll-driven
 * animations: blocks below the fold start hidden (`data-reveal="pending"`) and fade in once
 * they scroll into view. Nothing happens under reduced motion or where CSS does it itself;
 * blocks already on screen are never hidden.
 */
export function useReveal(root: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const element = root.current;
    if (
      !element ||
      typeof IntersectionObserver === "undefined" ||
      CSS.supports("animation-timeline: view()") ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            (entry.target as HTMLElement).dataset.reveal = "shown";
            observer.unobserve(entry.target);
          }
        }
      },
      { rootMargin: "0px 0px -10% 0px" },
    );
    for (const block of element.querySelectorAll<HTMLElement>(".reveal")) {
      if (block.getBoundingClientRect().top < window.innerHeight) {
        continue;
      }
      block.dataset.reveal = "pending";
      observer.observe(block);
    }
    return () => observer.disconnect();
  }, [root]);
}
