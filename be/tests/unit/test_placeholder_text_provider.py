import pytest

from app.errors import ProviderValidationError
from app.providers.base import GeneratedScript
from app.providers.placeholder_text import PlaceholderTextProvider, primary_language


async def _script(language: str = "az-AZ", scene_count: int = 5) -> GeneratedScript:
    return await PlaceholderTextProvider().generate_script(
        topic="  history of tea ",
        language=language,
        scene_count=scene_count,
        target_duration_seconds=40,
    )


async def test_returns_requested_scene_count_with_all_fields() -> None:
    script = await _script(scene_count=5)

    assert script.title == "history of tea"
    assert len(script.scenes) == 5
    for number, scene in enumerate(script.scenes, start=1):
        assert "history of tea" in scene.narration
        assert str(number) in scene.narration
        assert f"Scene {number} of 5:" in scene.image_prompt
        assert scene.subject_names == ["Guide"]


async def test_output_validates_against_generated_script() -> None:
    script = await _script()

    assert GeneratedScript.model_validate_json(script.model_dump_json()) == script


async def test_narration_follows_language_and_image_prompt_stays_english() -> None:
    azerbaijani = await _script(language="az-AZ")
    english = await _script(language="en-US")

    assert azerbaijani.scenes[0].narration.startswith("Səhnə 1")
    assert english.scenes[0].narration.startswith("Scene 1")
    assert azerbaijani.scenes[0].image_prompt == english.scenes[0].image_prompt


async def test_is_deterministic() -> None:
    assert await _script() == await _script()


@pytest.mark.parametrize("scene_count", [2, 21])
async def test_scene_count_outside_schema_limits_is_a_validation_error(scene_count: int) -> None:
    with pytest.raises(ProviderValidationError):
        await _script(scene_count=scene_count)


@pytest.mark.parametrize(
    ("language", "expected"),
    [("az-AZ", "az"), ("RU-ru", "ru"), ("tr", "tr"), ("ja-JP", "en"), ("en-GB", "en")],
)
def test_primary_language_falls_back_to_english(language: str, expected: str) -> None:
    assert primary_language(language) == expected
