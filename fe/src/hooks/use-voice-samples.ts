"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  mediaUrl,
  requestVoiceSample,
  type TtsProviderName,
  type VoiceRead,
} from "@/lib/api-client";
import { waitForJob } from "@/lib/jobs";
import { queryKeys } from "@/lib/query-keys";
import { GEMINI_TTS } from "@/lib/tts-providers";

/**
 * Plays prebuilt voices' samples in `language`, one at a time. A Gemini voice without a
 * stored sample gets one first (a short job), then plays; the voice list is refreshed so the
 * next listen is instant. M28: an ElevenLabs voice plays its own free preview (if it has
 * one); nothing is made for it.
 */
export function useVoiceSamplePlayer(language: string, provider: TtsProviderName = GEMINI_TTS) {
  const queryClient = useQueryClient();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  // The voice the user asked for last: a slower sample that finishes later does not play.
  const wantedRef = useRef<string | null>(null);
  const [loadingVoice, setLoadingVoice] = useState<string | null>(null);
  const [playingVoice, setPlayingVoice] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(
    () => () => {
      audioRef.current?.pause();
    },
    [],
  );

  const audio = useCallback(() => {
    if (audioRef.current === null) {
      const element = new Audio();
      element.addEventListener("ended", () => setPlayingVoice(null));
      audioRef.current = element;
    }
    return audioRef.current;
  }, []);

  const stop = useCallback(() => {
    wantedRef.current = null;
    audioRef.current?.pause();
    setPlayingVoice(null);
  }, []);

  const play = useCallback(
    async (voiceName: string, sampleUrl: string) => {
      const element = audio();
      element.src = mediaUrl(sampleUrl);
      try {
        await element.play();
        setPlayingVoice(voiceName);
      } catch {
        // Blocked by the browser (no user gesture left after the wait): the sample is stored
        // now, so the next press plays it at once.
        setPlayingVoice(null);
      }
    },
    [audio],
  );

  const toggle = useCallback(
    async (voice: VoiceRead) => {
      const voiceName = voice.short_name;
      setError(null);
      if (playingVoice === voiceName) {
        stop();
        return;
      }
      audioRef.current?.pause();
      setPlayingVoice(null);
      wantedRef.current = voiceName;
      if (voice.sample_url) {
        await play(voiceName, voice.sample_url);
        return;
      }
      if (provider !== GEMINI_TTS) {
        return;
      }
      setLoadingVoice(voiceName);
      try {
        let sample = await requestVoiceSample(voiceName, language);
        if (sample.sample_url === null && sample.job !== null) {
          await waitForJob(sample.job.id);
          sample = await requestVoiceSample(voiceName, language);
        }
        void queryClient.invalidateQueries({ queryKey: queryKeys.voices(GEMINI_TTS, language) });
        if (wantedRef.current === voiceName && sample.sample_url !== null) {
          await play(voiceName, sample.sample_url);
        }
      } catch (caught) {
        if (wantedRef.current === voiceName) {
          setError(caught);
        }
      } finally {
        setLoadingVoice((current) => (current === voiceName ? null : current));
      }
    },
    [language, play, playingVoice, provider, queryClient, stop],
  );

  return {
    loadingVoice,
    playingVoice,
    error,
    dismissError: () => setError(null),
    toggle,
    stop,
  };
}
