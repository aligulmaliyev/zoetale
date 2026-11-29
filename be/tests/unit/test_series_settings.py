"""Effective settings of narration projects and episodes (§5), and image type detection
for style uploads (magic bytes, never the name)."""

import pytest

from app.db.enums import TtsProviderName
from app.services.project_settings import effective_settings
from app.storage.local import detect_image_mime_type
from tests.factories import add_character, make_episode, make_project, make_series
from tests.fakes.providers import tiny_png


def test_a_narration_project_uses_its_own_settings() -> None:
    project = make_project()

    settings = effective_settings(project)

    assert (settings.language, settings.aspect_ratio, settings.voice_name) == (
        "en-US",
        "16:9",
        "Kore",
    )
    assert (settings.target_duration_seconds, settings.is_subtitles_enabled) == (30, False)


def test_an_episode_inherits_the_series_standards_with_its_overrides() -> None:
    series = make_series()
    series.tts_provider, series.voice_name, series.narration_style = (
        TtsProviderName.gemini,
        "Kore",
        "calm",
    )
    series.is_subtitles_enabled = True
    episode = make_episode(series, [add_character(series, "Ada")])

    inherited = effective_settings(episode)
    episode.target_duration_seconds, episode.is_subtitles_enabled = 90, False
    overridden = effective_settings(episode)

    assert (inherited.tts_provider, inherited.voice_name, inherited.narration_style) == (
        TtsProviderName.gemini,
        "Kore",
        "calm",
    )
    assert (inherited.target_duration_seconds, inherited.is_subtitles_enabled) == (30, True)
    assert (overridden.target_duration_seconds, overridden.is_subtitles_enabled) == (90, False)
    assert overridden.style_prompt == series.style_prompt


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (tiny_png(), "image/png"),
        (b"\xff\xd8\xff\xdb" + b"\x00" * 8, "image/jpeg"),
        (b"RIFF\x10\x00\x00\x00WEBPVP8L" + b"\x00" * 8, "image/webp"),
        (b"", None),
        (b"\x89PNG", None),
        (b"RIFF\x10\x00\x00\x00AVI LIST", None),
        (b"GIF89a", None),
        (b"<?xml version='1.0'?><svg/>", None),
    ],
    ids=["png", "jpeg", "webp", "empty", "truncated-png", "avi", "gif", "svg"],
)
def test_image_type_comes_from_the_first_bytes(data: bytes, expected: str | None) -> None:
    assert detect_image_mime_type(data) == expected
