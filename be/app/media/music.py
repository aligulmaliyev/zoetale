"""An episode's music in the render (CLAUDE.md §5 "Sound: ambience and music"): the plan
and the ffmpeg arguments of the looped, ducked background bed (pure functions).

The intro plays before the first scene and the outro after the last, each as its own
title-card segment (`media/title_cards.py`, with the track as its sound). The bed plays
under the scenes: the track repeated with a crossfade at every loop point (`acrossfade`, so
the seam is not heard), cut to the scenes' length, faded in and out, and ducked in the
speech intervals on the same curve as the ambience (`media/ambience.py`).
"""

import math
from dataclasses import dataclass, field
from pathlib import Path

from app.media.ffmpeg import AUDIO_SAMPLE_RATE_HZ, RENDER_FPS
from app.media.inputs import MediaInput

# A crossfade longer than half the track would eat the track.
MIN_LOOP_CROSSFADE_MS = 10


@dataclass(frozen=True)
class MusicMix:
    """MUSIC_BED_LEVEL_DB, MUSIC_DUCK_DB, MUSIC_DUCK_RAMP_MS, MUSIC_FADE_MS,
    MUSIC_LOOP_CROSSFADE_MS, MUSIC_INTRO_MAX_SECONDS."""

    bed_level_db: float = -20.0
    duck_db: float = -10.0
    ramp_ms: int = 300
    fade_ms: int = 1500
    loop_crossfade_ms: int = 2000
    intro_max_seconds: int = 15


@dataclass(frozen=True)
class MusicCard:
    """An intro or outro segment: its track, its length (whole frames), and its text."""

    track_id: str
    path: str
    duration_ms: int
    lines: tuple[str, ...]


@dataclass(frozen=True)
class MusicBed:
    track_id: str
    path: str
    track_duration_ms: int


@dataclass(frozen=True)
class MusicPlan:
    """What an episode's render plays for music; empty for no music."""

    intro: MusicCard | None = None
    bed: MusicBed | None = None
    outro: MusicCard | None = None
    # The card background: the series' first style image (None: a plain dark colour).
    background_path: str | None = None
    mix: MusicMix = field(default_factory=MusicMix)

    @property
    def snapshot(self) -> list[dict[str, str]]:
        """The tracks used, for `render_assets.music_snapshot`."""
        used = (("intro", self.intro), ("bed", self.bed), ("outro", self.outro))
        return [{"role": role, "id": item.track_id} for role, item in used if item is not None]

    @property
    def intro_ms(self) -> int:
        return self.intro.duration_ms if self.intro is not None else 0


def card_duration_ms(track_duration_ms: int, max_seconds: int, *, fps: int = RENDER_FPS) -> int:
    """An intro or outro lasts its track, at most `max_seconds`, in whole frames."""
    frames = max(1, round(min(track_duration_ms, max_seconds * 1000) * fps / 1000))
    return math.floor(frames * 1000 / fps)


def loop_count(track_ms: int, total_ms: int, crossfade_ms: int) -> int:
    """How many copies of the track cover `total_ms` when each join overlaps
    `crossfade_ms`."""
    if track_ms <= 0:
        raise ValueError("A track has a positive length.")
    if total_ms <= track_ms:
        return 1
    return 1 + math.ceil((total_ms - track_ms) / (track_ms - crossfade_ms))


def effective_crossfade_ms(track_ms: int, crossfade_ms: int) -> int:
    """The crossfade, shortened for a short track (at most half of it)."""
    return max(MIN_LOOP_CROSSFADE_MS, min(crossfade_ms, track_ms // 2))


def build_music_bed_arguments(
    *,
    track_path: MediaInput,
    track_duration_ms: int,
    total_ms: int,
    mix: MusicMix,
    volume_expression: str,
    output_path: Path,
) -> list[str]:
    """The bed under the scenes as a PCM WAV of exactly `total_ms`: the track looped with a
    crossfade at each seam, faded in and out, at the level and ducking of
    `volume_expression` (the curve of `media/ambience.py`, an expression of `t`)."""
    crossfade_ms = effective_crossfade_ms(track_duration_ms, mix.loop_crossfade_ms)
    copies = loop_count(track_duration_ms, total_ms, crossfade_ms)
    total = f"{total_ms / 1000:.3f}"
    fade = min(mix.fade_ms, total_ms // 2) / 1000
    inputs = [argument for _ in range(copies) for argument in ("-i", str(track_path))]
    audio_format = (
        f"aresample={AUDIO_SAMPLE_RATE_HZ},aformat=sample_fmts=fltp:channel_layouts=stereo"
    )
    filters = [f"[{index}:a:0]{audio_format}[t{index}]" for index in range(copies)]
    looped = "[t0]"
    for index in range(1, copies):
        label = f"[l{index}]"
        filters.append(
            f"{looped}[t{index}]acrossfade=d={crossfade_ms / 1000:.3f}:c1=tri:c2=tri{label}"
        )
        looped = label
    filters.append(
        f"{looped}apad=whole_dur={total},atrim=end={total},asetpts=N/SR/TB,"
        f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={total_ms / 1000 - fade:.3f}:d={fade:.3f},"
        f"volume='{volume_expression}':eval=frame,"
        "aformat=sample_fmts=s16:channel_layouts=stereo[bed]"
    )
    return [
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[bed]",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
