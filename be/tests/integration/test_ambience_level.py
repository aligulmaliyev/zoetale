"""Every generated or uploaded clip sound is stored at the reference loudness: a sound far
too quiet to hear under the voices (an ElevenLabs sound measured -48 LUFS) comes out at
the target, and silence stays silence. Measured independently with `ebur128`."""

import shutil
from pathlib import Path

import pytest

from app.media.ffmpeg import AmbienceSegment, run_ffmpeg
from app.media.loudness import LoudnessTargets
from app.media.probe import probe_duration_ms
from app.services.ambience_service import write_normalized_ambience
from app.storage.local import LocalStorage
from tests.integration.loudness_support import channel_peaks_db, measure

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")

REFERENCE = LoudnessTargets(integrated_lufs=-20, true_peak_dbtp=-2, loudness_range_lu=20)
DURATION_MS = 7562


async def _source(storage: LocalStorage, name: str, lavfi: str) -> Path:
    """A 7.6 s stereo MP3, as ElevenLabs answers."""
    path = storage.resolve(f"raw/{name}.mp3")
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        [
            *("-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", lavfi),
            *("-ac", "2", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k", str(path)),
        ],
        timeout_seconds=60,
    )
    return path


async def _store(storage: LocalStorage, source: Path) -> Path:
    await write_normalized_ambience(
        storage,
        segments=[AmbienceSegment(source, DURATION_MS, has_audio=True)],
        relative_path="sound.m4a",
        reference=REFERENCE,
    )
    return storage.resolve("sound.m4a")


async def test_a_quiet_sound_is_stored_near_the_reference_loudness(storage: LocalStorage) -> None:
    source = await _source(
        storage, "quiet", "anoisesrc=color=pink:amplitude=0.02:duration=7.6:seed=1"
    )
    assert (await measure(source)).integrated_lufs < -45  # inaudible under the voices

    stored = await _store(storage, source)

    loudness = await measure(stored)
    assert loudness.integrated_lufs == pytest.approx(-20, abs=1.0)
    assert loudness.true_peak_dbtp <= -2 + 0.3
    assert await probe_duration_ms(stored, stream="a:0") == pytest.approx(DURATION_MS, abs=30)
    assert not storage.resolve("sound.m4a.partial.m4a").exists()


async def test_silence_is_stored_as_silence(storage: LocalStorage) -> None:
    source = await _source(storage, "silent", "anullsrc=r=44100:cl=stereo,atrim=end=7.6")

    stored = await _store(storage, source)

    assert all(peak < -90 for peak in await channel_peaks_db(stored))
    assert await probe_duration_ms(stored, stream="a:0") == pytest.approx(DURATION_MS, abs=30)
