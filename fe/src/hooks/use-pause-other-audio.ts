"use client";

import { useEffect } from "react";

/** Only one audio plays at a time: starting any player pauses the others (incl. "Play all"). */
export function usePauseOtherAudio() {
  useEffect(() => {
    function handlePlay(event: Event) {
      for (const audio of document.querySelectorAll("audio")) {
        if (audio !== event.target && !audio.paused) {
          audio.pause();
        }
      }
    }
    document.addEventListener("play", handlePlay, true);
    return () => document.removeEventListener("play", handlePlay, true);
  }, []);
}
