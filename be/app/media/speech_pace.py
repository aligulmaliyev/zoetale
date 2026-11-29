"""M37 E: one speech pace for both TTS providers (`plans/milestones/M37/M37-decisions.md` 13).

- **Gemini:** a fixed sentence joins the style (`with_pace`), so the style snapshot
  records it and a change is a style change.
- **ElevenLabs:** `eleven_v3` has no speed setting, so the sentence is taken out of the
  style again (`split_pace`; it would otherwise turn into audio tags) and the MP3 is
  time-stretched with ffmpeg `atempo` (pitch kept), its word times scaled to match.

`normal` adds nothing, so speech made before stays comparable.
"""

from dataclasses import replace

from app.db.enums import SpeechPace
from app.media.ffmpeg import run_ffmpeg
from app.media.subtitles import TimedWord, build_proportional_srt, build_timed_srt, parse_srt
from app.providers.base import SynthesizedAudio

PACE_SENTENCES: dict[SpeechPace, str] = {
    SpeechPace.slow: "Speak a little slower than usual, at a calm, natural pace.",
    SpeechPace.fast: "Speak a little faster than usual, brisk but clear.",
}
# ElevenLabs: how much faster the stretched speech plays (below 1: slower).
TEMPO: dict[SpeechPace, float] = {SpeechPace.slow: 0.9, SpeechPace.fast: 1.1}
_SEPARATOR = "; "
_TIMEOUT_SECONDS = 120.0


def with_pace(style: str, pace: SpeechPace) -> str:
    """The style with the pace's sentence after it (`normal`: unchanged)."""
    sentence = PACE_SENTENCES.get(pace)
    if sentence is None:
        return style
    return f"{style.strip()}{_SEPARATOR}{sentence}" if style.strip() else sentence


def split_pace(style: str | None) -> tuple[str | None, SpeechPace]:
    """The style without a pace sentence, and the pace it named (`normal` without one)."""
    if not style:
        return style, SpeechPace.normal
    parts = [part.strip() for part in style.split(_SEPARATOR)]
    for pace, sentence in PACE_SENTENCES.items():
        if sentence in parts:
            rest = _SEPARATOR.join(part for part in parts if part != sentence)
            return rest or None, pace
    return style, SpeechPace.normal


def build_atempo_arguments(tempo: float) -> list[str]:
    """MP3 on stdin, time-stretched by `tempo` (pitch kept), MP3 on stdout."""
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "mp3",
        "-i",
        "pipe:0",
        "-filter:a",
        f"atempo={tempo}",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        "-f",
        "mp3",
        "pipe:1",
    ]


def scale_words(words: tuple[TimedWord, ...], tempo: float) -> tuple[TimedWord, ...]:
    """Word times of speech played `tempo` times as fast."""
    return tuple(
        replace(word, start_ms=round(word.start_ms / tempo), end_ms=round(word.end_ms / tempo))
        for word in words
    )


def _length_ms(audio: SynthesizedAudio) -> int:
    if audio.duration_ms is not None:
        return audio.duration_ms
    if audio.words:
        return audio.words[-1].end_ms
    cues = parse_srt(audio.subtitles_srt)
    return cues[-1].end_ms if cues else 0


async def stretch_speech(audio: SynthesizedAudio, text: str, pace: SpeechPace) -> SynthesizedAudio:
    """The speech at `pace` (`normal`: unchanged); the file is measured afterwards."""
    tempo = TEMPO.get(pace)
    if tempo is None:
        return audio
    mp3 = await run_ffmpeg(
        build_atempo_arguments(tempo), timeout_seconds=_TIMEOUT_SECONDS, input_bytes=audio.audio_mp3
    )
    if audio.words:
        words = scale_words(audio.words, tempo)
        srt = build_timed_srt(text, words)
        if srt is not None:
            return SynthesizedAudio(audio_mp3=mp3, subtitles_srt=srt, words=words)
    srt = build_proportional_srt(text, round(_length_ms(audio) / tempo))
    return SynthesizedAudio(audio_mp3=mp3, subtitles_srt=srt)
