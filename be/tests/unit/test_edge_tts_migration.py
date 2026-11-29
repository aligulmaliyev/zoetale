"""The pure planning of migration 0009 (edge-tts removal), tested like the state machine."""

import importlib.util
import uuid
from pathlib import Path
from types import ModuleType

import pytest

from app.providers.gemini_voices import PREBUILT_VOICES

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "2026_09_30_0009_remove_edge_tts.py"
)


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0009", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration = _load_migration()


def _character(voice: str) -> tuple[uuid.UUID, object]:
    character_id = uuid.uuid4()
    return character_id, migration.CharacterVoice(character_id, voice)


def test_the_migration_knows_every_prebuilt_voice_in_name_order() -> None:
    assert list(migration.PREBUILT_VOICE_ORDER) == sorted(PREBUILT_VOICES)
    assert migration.NARRATOR_VOICE in PREBUILT_VOICES


def test_edge_characters_get_unused_voices_in_order_skipping_the_narrator() -> None:
    first_id, first = _character("en-US-GuyNeural")
    second_id, second = _character("en-US-JennyNeural")

    assert migration.plan_character_voices([first, second]) == {
        first_id: "Achernar",
        second_id: "Achird",
    }


def test_gemini_voices_are_kept_and_not_given_to_others() -> None:
    kept_id, kept = _character("Achernar")
    designed_id, designed = _character("voice_abc123")
    edge_id, edge = _character("en-US-GuyNeural")

    planned = migration.plan_character_voices([kept, designed, edge])

    assert planned == {edge_id: "Achird"}
    assert kept_id not in planned and designed_id not in planned


def test_voices_repeat_only_when_every_voice_is_taken() -> None:
    characters = [_character("en-US-GuyNeural") for _ in range(31)]

    planned = migration.plan_character_voices([character for _, character in characters])

    picks = [planned[character_id] for character_id, _ in characters]
    assert len(set(picks[:29])) == 29
    assert "Kore" not in picks[:29]
    assert picks[29:] == ["Achernar", "Achernar"]


@pytest.mark.parametrize(
    ("stage", "is_speech_invalidated", "expected"),
    [
        ("render", True, "voiceover"),
        ("render", False, "render"),
        ("voiceover", True, "voiceover"),
        ("storyboard", True, "storyboard"),
        ("script", True, "script"),
        ("completed", True, "completed"),
    ],
)
def test_stage_moves_back_to_the_voiceover_only_from_later_stages(
    stage: str, is_speech_invalidated: bool, expected: str
) -> None:
    assert (
        migration.stage_after_speech_invalidation(
            stage, is_speech_invalidated=is_speech_invalidated
        )
        == expected
    )
