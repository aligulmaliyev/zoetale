"""Character drafts and voice suggestions (M16): answer validation, the placeholder and
Gemini text providers (against the HTTP stub), voice profiles, and suggestion states."""

import json
import uuid

import pytest
from pydantic import ValidationError

from app.db.enums import VoiceSuggestionStatus
from app.db.models.voice_suggestion import VoiceSuggestion
from app.errors import InvalidTransitionError, ProviderValidationError
from app.providers.base import (
    CastMember,
    CharacterBrief,
    VoiceProfile,
    validate_character_draft,
    validate_voice_suggestions,
)
from app.providers.gemini_text import (
    GeminiTextProvider,
    build_character_draft_prompt,
    build_voice_ranking_prompt,
    response_schema,
)
from app.providers.gemini_voices import PREBUILT_VOICES, VOICE_TRAITS
from app.providers.placeholder_text import PlaceholderTextProvider
from app.services.character_drafting import suggestion_id, used_voices, voice_profiles
from app.services.state_machine import set_voice_suggestion_status
from tests.factories import add_character, make_series
from tests.fakes.gemini_http import GeminiHttpStub, text_interaction

DRAFT = {
    "name": "Qara Quzu",
    "personality": "Utancaqdır, amma maraqlıdır.",
    "visual_description": "A small black lamb with a red scarf.",
    "voice_style": "soft, shy",
}
ADA = CastMember(name="Ada", personality="Brave.", visual_description="A tall fox.")
QUZU = CharacterBrief(
    name="Quzu", personality="Shy.", visual_description="A black lamb.", voice_style="soft"
)


def profile(name: str, *, is_used: bool = False) -> VoiceProfile:
    traits = VOICE_TRAITS[name]
    return VoiceProfile(
        name=name,
        description=PREBUILT_VOICES[name],
        gender=traits.gender,
        tone=traits.tone,
        is_used=is_used,
    )


VOICES = [profile("Achernar"), profile("Kore", is_used=True), profile("Puck"), profile("Zephyr")]


def suggestions(*names: str, sample: str = "Salam, mən Quzuyam.") -> str:
    return json.dumps(
        {
            "suggestions": [{"voice_name": name, "reason": "Uyğundur."} for name in names],
            "sample_text": sample,
        }
    )


# --- Validation ---------------------------------------------------------------------------


def test_a_draft_may_not_take_a_series_name_or_narrator() -> None:
    assert validate_character_draft(json.dumps(DRAFT), ["Ada"]).name == "Qara Quzu"
    for name in ("qara quzu", " QARA QUZU "):
        with pytest.raises(ValidationError, match="already has"):
            validate_character_draft(json.dumps({**DRAFT, "name": name}), ["Qara Quzu"])
    with pytest.raises(ValidationError, match="reserved"):
        validate_character_draft(json.dumps({**DRAFT, "name": "Narrator"}), [])


@pytest.mark.parametrize(
    ("field", "value"), [("name", ""), ("name", "x" * 61), ("visual_description", "")]
)
def test_a_draft_respects_the_character_limits(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        validate_character_draft(json.dumps({**DRAFT, field: value}), [])


def _validate(raw: str) -> object:
    return validate_voice_suggestions(
        raw, voice_names=[voice.name for voice in VOICES], count=3, sample_max_chars=40
    )


def test_suggestions_are_exactly_n_distinct_offered_voices() -> None:
    assert _validate(suggestions("Puck", "Achernar", "Zephyr"))
    for bad, message in [
        (suggestions("Puck", "Achernar"), "exactly 3"),
        (suggestions("Puck", "Puck", "Zephyr"), "repeat"),
        (suggestions("Puck", "Achernar", "Charon"), "Unknown voices"),
        (suggestions("Puck", "Achernar", "Zephyr", sample="x" * 41), "longer than 40"),
    ]:
        with pytest.raises(ValidationError, match=message):
            _validate(bad)


# --- Placeholder text provider ----------------------------------------------------------------


async def test_the_placeholder_draft_uses_the_phrase_and_avoids_taken_names() -> None:
    provider = PlaceholderTextProvider()

    draft = await provider.draft_character(
        phrase="  qara   quzu ",
        language="az-AZ",
        world_description="",
        tone="",
        target_audience="",
        style_prompt="",
        existing=[ADA, CastMember("Qara quzu", "", "x"), CastMember("Qara quzu 2", "", "x")],
    )

    assert draft.name == "Qara quzu 3"
    assert draft.personality.startswith("Qara quzu 3 maraqlı")
    assert "Qara quzu 3" in draft.visual_description


async def test_the_placeholder_ranks_unused_voices_first_in_order() -> None:
    answer = await PlaceholderTextProvider().suggest_voices(
        character=QUZU,
        language="az-AZ",
        tone="",
        target_audience="",
        voices=VOICES,
        count=3,
        sample_max_chars=160,
    )

    assert [item.voice_name for item in answer.suggestions] == ["Achernar", "Puck", "Zephyr"]
    assert answer.sample_text == "Salam, mən Quzu! Tanış olmağıma şadam."


async def test_the_placeholder_cannot_suggest_more_voices_than_there_are() -> None:
    with pytest.raises(ProviderValidationError):
        await PlaceholderTextProvider().suggest_voices(
            character=QUZU,
            language="en",
            tone="",
            target_audience="",
            voices=VOICES[:2],
            count=3,
            sample_max_chars=160,
        )


# --- Gemini text provider -------------------------------------------------------------------


def _gemini(stub: GeminiHttpStub) -> GeminiTextProvider:
    return GeminiTextProvider(
        client=stub.client(),
        model="text-model",
        thinking_level="low",
        timeout_seconds=5,
        max_attempts=3,
        retry_base_delay_seconds=0,
    )


async def _draft(provider: GeminiTextProvider) -> object:
    return await provider.draft_character(
        phrase="qara quzu",
        language="az-AZ",
        world_description="A village.",
        tone="warm",
        target_audience="children",
        style_prompt="flat 2D",
        existing=[ADA],
    )


async def test_gemini_drafts_with_structured_output_and_its_own_rules() -> None:
    stub = GeminiHttpStub(text_interaction(json.dumps(DRAFT)))

    draft = await _draft(_gemini(stub))

    assert draft == validate_character_draft(json.dumps(DRAFT), [])
    body = stub.request_bodies[0]
    assert body["store"] is False
    assert body["response_format"]["schema"] == response_schema(type(draft))
    assert "You design characters" in body["system_instruction"]
    assert "The user typed: qara quzu" in body["input"]


async def test_gemini_asks_again_when_the_draft_takes_a_series_name() -> None:
    taken = json.dumps({**DRAFT, "name": "Ada"})
    stub = GeminiHttpStub(text_interaction(taken), text_interaction(json.dumps(DRAFT)))

    await _draft(_gemini(stub))
    with pytest.raises(ProviderValidationError, match="CharacterDraft"):
        await _draft(_gemini(GeminiHttpStub(text_interaction(taken), text_interaction(taken))))

    assert len(stub.request_bodies) == 2


async def test_gemini_suggestions_are_validated_against_the_offered_voices() -> None:
    unknown = suggestions("Puck", "Achernar", "Charon")
    stub = GeminiHttpStub(
        text_interaction(unknown), text_interaction(suggestions("Puck", "Achernar", "Zephyr"))
    )

    answer = await _gemini(stub).suggest_voices(
        character=QUZU,
        language="az-AZ",
        tone="warm",
        target_audience="children",
        voices=VOICES,
        count=3,
        sample_max_chars=160,
    )

    assert [item.voice_name for item in answer.suggestions] == ["Puck", "Achernar", "Zephyr"]
    assert len(stub.request_bodies) == 2
    assert "You cast voices" in stub.request_bodies[0]["system_instruction"]


def test_the_prompts_carry_the_series_and_the_voices() -> None:
    draft_prompt = build_character_draft_prompt(
        phrase="canavar",
        language="az-AZ",
        world_description="A forest.",
        tone="",
        target_audience="kids",
        style_prompt="watercolor",
        existing=[ADA],
    )
    ranking_prompt = build_voice_ranking_prompt(
        character=QUZU,
        language="az-AZ",
        tone="warm",
        target_audience="",
        voices=VOICES,
        count=3,
        sample_max_chars=160,
    )

    assert draft_prompt.splitlines() == [
        "The user typed: canavar",
        "Series language (BCP 47): az-AZ",
        "World / setting: A forest.",
        "Target audience: kids",
        "Visual style: watercolor",
        "Existing characters (do not repeat their names or looks):",
        "- Ada: Brave.; look: A tall fox.",
    ]
    assert "- Kore: Firm; female; firm, confident, clear; already used in the series" in (
        ranking_prompt
    )
    assert "Number of suggestions: exactly 3" in ranking_prompt
    assert "Voice style: soft" in ranking_prompt


# --- Voices and suggestion states ---------------------------------------------------------------


def test_every_prebuilt_voice_has_traits_that_are_not_verified_yet() -> None:
    assert set(VOICE_TRAITS) == set(PREBUILT_VOICES)
    assert {traits.gender for traits in VOICE_TRAITS.values()} == {"female", "male"}
    assert not any(traits.is_verified for traits in VOICE_TRAITS.values())


def test_voice_profiles_mark_the_narrator_and_other_characters_as_used() -> None:
    series = make_series()
    series.voice_name = "Kore"
    ada = add_character(series, "Ada", "Achernar")
    add_character(series, "Max", "Puck")

    profiles = voice_profiles(series.tts_provider, used_voices(series, ada))

    assert [item.name for item in profiles] == sorted(PREBUILT_VOICES)
    assert sorted(item.name for item in profiles if item.is_used) == ["Kore", "Puck"]


def test_suggestion_ids_are_stable_per_job_and_rank() -> None:
    job_id = uuid.uuid4()

    assert suggestion_id(job_id, 1) == suggestion_id(job_id, 1)
    assert suggestion_id(job_id, 1) != suggestion_id(job_id, 2)


@pytest.mark.parametrize("target", [VoiceSuggestionStatus.used, VoiceSuggestionStatus.discarded])
def test_an_open_suggestion_closes_once(target: VoiceSuggestionStatus) -> None:
    suggestion = VoiceSuggestion(status=VoiceSuggestionStatus.open)

    set_voice_suggestion_status(suggestion, target)

    assert suggestion.status is target
    for again in VoiceSuggestionStatus:
        with pytest.raises(InvalidTransitionError):
            set_voice_suggestion_status(suggestion, again)
