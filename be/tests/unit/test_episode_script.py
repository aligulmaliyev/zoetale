"""Episode scripts: the Pydantic schema and its cast check, the placeholder provider, and
the Gemini call. The writer uses the given cast and never invents characters."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from app.errors import ProviderValidationError
from app.providers.base import (
    MAX_CAST_PER_EPISODE,
    MAX_CHARACTERS_PER_SERIES,
    MAX_LINES_PER_SCENE,
    NARRATOR_SPEAKER,
    CastMember,
    GeneratedEpisodeScript,
    WrittenEpisodeScript,
    WrittenScript,
    validate_episode_script,
)
from app.providers.gemini_text import (
    GeminiTextProvider,
    build_episode_script_prompt,
    response_schema,
)
from app.providers.placeholder_text import PlaceholderTextProvider
from tests.fakes.gemini_http import GeminiHttpStub, text_interaction

CAST = [
    CastMember(name="Ada", personality="Curious.", visual_description="A girl in a red coat."),
    CastMember(name="Max", personality="Calm.", visual_description="A silver robot."),
]
CAST_NAMES = [member.name for member in CAST]


def _scene(lines: list[dict[str, str]], names: list[str] | None = None) -> dict[str, Any]:
    return {
        "shot": "medium_two_shot",
        "image_prompt": "Two friends.",
        "character_names": names or ["Ada"],
        "lines": lines,
        "has_dialogue_on_screen": True,
    }


def _script(scenes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    default_scene = _scene([{"speaker": "Ada", "text": "Hi."}])
    return {"title": "Tea", "scenes": scenes or [default_scene] * 3}


def _narrator_script() -> dict[str, Any]:
    scene = {
        "shot": "wide",
        "image_prompt": "A shop window.",
        "character_names": [],
        "lines": [{"speaker": "narrator", "text": "Hi."}],
        "has_dialogue_on_screen": False,
    }
    return _script([scene] * 3)


def _gemini(stub: GeminiHttpStub) -> GeminiTextProvider:
    return GeminiTextProvider(
        client=stub.client(),
        model="text-model",
        thinking_level="low",
        timeout_seconds=5,
        max_attempts=1,
        retry_base_delay_seconds=0,
    )


async def _generate(
    provider: GeminiTextProvider | PlaceholderTextProvider, **overrides: Any
) -> GeneratedEpisodeScript:
    arguments: dict[str, Any] = {
        "topic": " tea ",
        "language": "en-US",
        "scene_count": 3,
        "target_duration_seconds": 30,
        "cast": CAST,
        "world_description": "A seaside town.",
        "tone": "warm",
        "target_audience": "children",
    }
    return await provider.generate_episode_script(**(arguments | overrides))


# --- Schema and cast ----------------------------------------------------------------------


def test_valid_script_with_narrator_and_case_insensitive_names() -> None:
    scene = _scene(
        [{"speaker": "narrator", "text": "Once."}, {"speaker": "ada", "text": "Hi."}],
        names=["MAX"],
    )

    script = validate_episode_script(json.dumps(_script([scene] * 3)), CAST_NAMES)

    assert script.scenes[0].lines[0].speaker == NARRATOR_SPEAKER
    assert script.scenes[0].lines[1].style == ""


@pytest.mark.parametrize(
    "script",
    [
        _script([_scene([{"speaker": "Zed", "text": "Hi."}])] * 3),
        _script([_scene([{"speaker": "Ada", "text": "Hi."}], names=["Zed"])] * 3),
    ],
    ids=["new-speaker", "new-character-in-image"],
)
def test_the_writer_cannot_invent_characters(script: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="outside the cast"):
        validate_episode_script(json.dumps(script), CAST_NAMES)


@pytest.mark.parametrize(
    "script",
    [
        _script([_scene([])] * 3),
        _script([_scene([{"speaker": "Ada", "text": "Hi."}] * 9)] * 3),
        _script([_scene([{"speaker": "Ada", "text": "Hi."}])] * 2),
    ],
    ids=["no-lines", "too-many-lines", "too-few-scenes"],
)
def test_limits_are_enforced(script: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        validate_episode_script(json.dumps(script), CAST_NAMES)


def test_limits_match_the_documented_values() -> None:
    assert (MAX_CAST_PER_EPISODE, MAX_CHARACTERS_PER_SERIES, MAX_LINES_PER_SCENE) == (6, 12, 8)


# --- Placeholder provider -----------------------------------------------------------------


async def test_placeholder_episode_is_deterministic_and_uses_only_the_cast() -> None:
    provider = PlaceholderTextProvider()
    script = await _generate(provider, scene_count=4)

    assert script == await _generate(provider, scene_count=4)
    assert validate_episode_script(script.model_dump_json(), CAST_NAMES) == script
    assert len(script.scenes) == 4
    assert script.scenes[0].lines[0].speaker == NARRATOR_SPEAKER
    assert [line.speaker for line in script.scenes[1].lines] == ["Ada", "Max"]
    assert all(scene.character_names == CAST_NAMES for scene in script.scenes)


async def test_placeholder_with_one_cast_member_lets_it_speak_every_line() -> None:
    script = await _generate(PlaceholderTextProvider(), cast=CAST[:1])

    speakers = {line.speaker for scene in script.scenes for line in scene.lines}
    assert speakers == {"Ada", NARRATOR_SPEAKER}


async def test_placeholder_dialogue_follows_language_and_visuals_stay_english() -> None:
    provider = PlaceholderTextProvider()
    azerbaijani = await _generate(provider, language="az-AZ")
    english = await _generate(provider, language="en-US")

    assert azerbaijani.scenes[1].lines[0].text.startswith("Səhnə 2")
    assert english.scenes[1].lines[0].text.startswith("Scene 2")
    assert azerbaijani.scenes[1].image_prompt == english.scenes[1].image_prompt


async def test_placeholder_rejects_scene_count_out_of_range() -> None:
    with pytest.raises(ProviderValidationError):
        await _generate(PlaceholderTextProvider(), scene_count=2)


async def test_placeholder_without_a_cast_has_the_narrator_speak_every_line() -> None:
    script = await _generate(PlaceholderTextProvider(), cast=[])

    assert all(scene.character_names == [] for scene in script.scenes)
    assert {line.speaker for scene in script.scenes for line in scene.lines} == {"narrator"}


async def test_gemini_is_told_when_the_cast_is_empty() -> None:
    stub = GeminiHttpStub(text_interaction(json.dumps(_narrator_script())))

    await _generate(_gemini(stub), cast=[])

    assert "Cast: none" in json.dumps(stub.request_bodies[0]["input"])


# --- Gemini -------------------------------------------------------------------------------


async def test_gemini_episode_sends_the_series_and_the_cast() -> None:
    stub = GeminiHttpStub(text_interaction(json.dumps(_script())))

    script = await _generate(_gemini(stub), language="az-AZ")

    assert script.scenes[0].lines[0].speaker == "Ada"
    body = stub.request_bodies[0]
    assert body["store"] is False
    assert "never invent" in body["system_instruction"].lower()
    assert "characters" not in body["response_format"]["schema"]["properties"]
    prompt = body["input"]
    assert "Dialogue language (BCP 47): az-AZ" in prompt
    assert "World / setting: A seaside town." in prompt
    assert "- Ada: personality: Curious.; look: A girl in a red coat." in prompt


async def test_gemini_episode_with_an_invented_speaker_is_retried_once_then_fails() -> None:
    invalid = json.dumps(_script([_scene([{"speaker": "Zed", "text": "Hi."}])] * 3))
    stub = GeminiHttpStub(text_interaction(invalid), text_interaction(invalid))

    with pytest.raises(ProviderValidationError):
        await _generate(_gemini(stub))

    assert len(stub.request_bodies) == 2


async def test_gemini_episode_recovers_when_the_retry_uses_the_cast() -> None:
    invalid = json.dumps(_script([_scene([{"speaker": "Zed", "text": "Hi."}])] * 3))
    stub = GeminiHttpStub(text_interaction(invalid), text_interaction(json.dumps(_script())))

    script = await _generate(_gemini(stub))

    assert len(script.scenes) == 3
    assert len(stub.request_bodies) == 2


def test_episode_prompt_names_the_limits_and_leaves_out_empty_series_fields() -> None:
    prompt = build_episode_script_prompt(
        topic="tea",
        language="en-US",
        scene_count=5,
        target_duration_seconds=50,
        cast=CAST,
        world_description="",
        tone="",
        target_audience="kids",
    )

    assert "exactly 5" in prompt
    assert "at most 8" in prompt
    assert "World / setting" not in prompt
    assert "Target audience: kids" in prompt


def test_schema_sent_to_gemini_drops_what_it_rejects() -> None:
    # M33: the writers answer with the image prompt in parts (`Written*`).
    schema = response_schema(WrittenEpisodeScript)
    text = json.dumps(schema)

    for keyword in ('"minLength"', '"maxLength"', '"default"'):
        assert keyword not in text
    # Top-level bounds stay; a nested array's maxItems is left to Pydantic (HTTP 400).
    assert schema["properties"]["scenes"]["maxItems"] == 20
    lines = schema["$defs"]["WrittenEpisodeScene"]["properties"]["lines"]
    assert lines["minItems"] == 1 and "maxItems" not in lines
    narration = json.dumps(response_schema(WrittenScript))
    for keyword in ('"minLength"', '"maxLength"', '"default"'):
        assert keyword not in narration


def test_the_writers_mark_a_background_crowd() -> None:
    # Release 1.9: both writers may say a scene keeps its crowd (false when left out).
    for model, scene in (
        (WrittenEpisodeScript, "WrittenEpisodeScene"),
        (WrittenScript, "WrittenScene"),
    ):
        properties = response_schema(model)["$defs"][scene]["properties"]
        assert properties["has_background_crowd"]["type"] == "boolean"
    crowded = _scene([{"speaker": "Ada", "text": "Hi."}]) | {"has_background_crowd": True}
    script = validate_episode_script(json.dumps(_script([crowded] * 3)), CAST_NAMES)
    assert script.scenes[0].has_background_crowd is True
    plain = validate_episode_script(json.dumps(_script()), CAST_NAMES)
    assert plain.scenes[0].has_background_crowd is False
