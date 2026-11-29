import pytest

from app.errors import InvalidTransitionError
from app.services.project_settings import parse_aspect_ratio
from app.services.script_service import scene_count_for_duration
from app.services.storyboard_service import (
    BACKGROUND_CROWD_LINE,
    KIT_TEXT_RULE,
    MAIN_SUBJECTS_LINE,
    NO_OTHERS_LINE,
    NO_TEXT_RULE,
    ONLY_LISTED_CHARACTERS_LINE,
    build_edit_prompt,
    build_image_prompt,
    others_lines,
)


@pytest.mark.parametrize(
    ("duration_seconds", "max_scenes", "expected"),
    [(30, None, 6), (60, None, 12), (5, None, 3), (600, None, 20), (60, 4, 4), (60, 1, 3)],
)
def test_scene_count_for_duration(
    duration_seconds: int, max_scenes: int | None, expected: int
) -> None:
    assert scene_count_for_duration(duration_seconds, max_scenes) == expected


def test_image_prompt_combines_style_scene_and_rules() -> None:
    prompt = build_image_prompt(
        style_prompt=" watercolor ", image_prompt="A red fox in snow", aspect_ratio="9:16"
    )
    assert prompt.startswith("Style: watercolor\n\nScene: A red fox in snow\n\n")
    assert "9:16 portrait" in prompt
    assert "No text, no captions, no watermarks" in prompt


def test_image_prompt_without_style() -> None:
    prompt = build_image_prompt(style_prompt="", image_prompt="A fox", aspect_ratio="16:9")
    assert prompt.startswith("Scene: A fox\n\n")
    assert "16:9 landscape" in prompt


def test_unknown_aspect_ratio_is_rejected() -> None:
    assert parse_aspect_ratio("16:9") == "16:9"
    with pytest.raises(InvalidTransitionError):
        parse_aspect_ratio("4:3")


@pytest.mark.parametrize(
    ("character_count", "has_background_crowd", "expected"),
    [
        (0, False, [NO_OTHERS_LINE]),
        (1, False, [ONLY_LISTED_CHARACTERS_LINE, NO_OTHERS_LINE]),
        (2, False, [ONLY_LISTED_CHARACTERS_LINE]),
        (0, True, [BACKGROUND_CROWD_LINE]),
        (1, True, [MAIN_SUBJECTS_LINE, BACKGROUND_CROWD_LINE]),
        (2, True, [MAIN_SUBJECTS_LINE, BACKGROUND_CROWD_LINE]),
    ],
)
def test_who_else_may_be_in_the_picture(
    character_count: int, has_background_crowd: bool, expected: list[str]
) -> None:
    lines = others_lines(character_count, has_background_crowd=has_background_crowd)
    assert [line for line in lines if line] == expected


def test_a_background_crowd_replaces_the_nobody_else_line() -> None:
    prompt = build_image_prompt(
        style_prompt="", image_prompt="A stadium", aspect_ratio="16:9", has_background_crowd=True
    )
    assert prompt.endswith(BACKGROUND_CROWD_LINE)
    assert NO_OTHERS_LINE not in prompt


def test_kit_text_allows_numbers_and_names_on_clothing() -> None:
    prompt = build_image_prompt(
        style_prompt="", image_prompt="A striker", aspect_ratio="16:9", allow_kit_text=True
    )
    assert KIT_TEXT_RULE in prompt
    assert NO_TEXT_RULE not in prompt
    edit = build_edit_prompt(instruction="Raise the arm", aspect_ratio="16:9", allow_kit_text=True)
    assert KIT_TEXT_RULE in edit
    plain = build_image_prompt(style_prompt="", image_prompt="A striker", aspect_ratio="16:9")
    assert NO_TEXT_RULE in plain
