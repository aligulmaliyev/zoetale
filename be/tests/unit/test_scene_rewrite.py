import pytest
from pydantic import ValidationError

from app.providers.base import RewriteLine, SceneToRewrite, validate_scene_rewrite
from app.providers.gemini_text import build_scene_rewrite_prompt
from app.providers.placeholder_text import PlaceholderTextProvider


def test_a_narration_rewrite_needs_narration_and_no_lines() -> None:
    assert (
        validate_scene_rewrite('{"narration": "Short.", "image_prompt": "A sea."}', 0).narration
        == "Short."
    )
    with pytest.raises(ValidationError):
        validate_scene_rewrite('{"narration": "", "image_prompt": "A sea."}', 0)
    with pytest.raises(ValidationError):
        validate_scene_rewrite('{"narration": "x", "lines": ["y"], "image_prompt": "A sea."}', 0)


def test_an_episode_rewrite_keeps_one_text_per_line() -> None:
    good = validate_scene_rewrite('{"lines": ["Hi!", "Bye."], "image_prompt": "A park."}', 2)
    assert good.lines == ["Hi!", "Bye."]
    for raw in (
        '{"lines": ["Hi!"], "image_prompt": "A park."}',
        '{"lines": ["Hi!", " "], "image_prompt": "A park."}',
    ):
        with pytest.raises(ValidationError):
            validate_scene_rewrite(raw, 2)


def _scene(lines: list[RewriteLine]) -> SceneToRewrite:
    return SceneToRewrite(
        language="az-AZ",
        tone="warm",
        narration="" if lines else "Rivers carry salt.",
        lines=lines,
        image_prompt="A river at dusk.",
        previous_text="Rain falls.",
        next_text="",
    )


def test_the_prompt_names_the_instruction_the_script_and_the_neighbours() -> None:
    prompt = build_scene_rewrite_prompt(
        scene=_scene([RewriteLine("Mira", "Salam!"), RewriteLine("narrator", "Gecə idi.")]),
        instruction="  daha qısa ",
    )
    assert "Instruction: daha qısa" in prompt
    assert "1. Mira: Salam!" in prompt
    assert "2. narrator: Gecə idi." in prompt
    assert "Previous scene: Rain falls." in prompt
    assert "Next scene" not in prompt


async def test_the_placeholder_marks_its_rewrite_and_keeps_the_shape() -> None:
    provider = PlaceholderTextProvider()
    narration = await provider.rewrite_scene(scene=_scene([]), instruction="shorter")
    episode = await provider.rewrite_scene(
        scene=_scene([RewriteLine("Mira", "Hi."), RewriteLine("Tom", "Yo.")]),
        instruction="funnier",
    )
    assert narration.narration == "Rivers carry salt. [shorter]"
    assert episode.lines == ["Hi. [funnier]", "Yo. [funnier]"]
    assert episode.image_prompt == "A river at dusk."
