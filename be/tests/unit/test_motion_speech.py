"""Who speaks when, as the motion prompt writer sees it (pure)."""

from app.db.enums import ContentStatus, MouthMotion
from app.db.models.dialogue_line import DialogueLine
from app.services.animation_service import (
    MOUTH_INSTRUCTIONS,
    SpokenLine,
    build_video_prompt,
    describe_speech,
    scene_speech,
)
from app.services.render_service import DialogueGaps
from tests.factories import (
    add_cartoon_scene,
    add_character,
    add_line,
    add_line_audio,
    make_episode,
    make_series,
)


def test_each_line_says_who_speaks_when_and_whether_they_are_in_the_picture() -> None:
    text = describe_speech(
        [
            SpokenLine(None, False, "Long ago...", 0, 2400),
            SpokenLine("Günay", True, " Bizim vaxtımızda... ", 2900, 6100),
            SpokenLine("Aydan", True, "Doğrudan?", 6700, 7800),
            SpokenLine("Murad", False, "Mən də gəlirəm!", 8300, 9500),
        ]
    )

    assert text.splitlines() == [
        "- 0.0-2.4 s, Narrator (off screen): Long ago...",
        "- 2.9-6.1 s, Günay (in the picture): Bizim vaxtımızda...",
        "- 6.7-7.8 s, Aydan (in the picture): Doğrudan?",
        "- 8.3-9.5 s, Murad (off screen): Mən də gəlirəm!",
    ]


def test_lines_without_measured_audio_keep_their_order_without_times() -> None:
    text = describe_speech([SpokenLine("Ada", True, "Hi!"), SpokenLine("Bo", True, "Hey.")])

    assert text.splitlines() == ["- Ada (in the picture): Hi!", "- Bo (in the picture): Hey."]


def test_narration_is_spoken_off_screen() -> None:
    assert describe_speech([SpokenLine(None, False, "The sun rises.")]) == (
        "- Narrator (off screen): The sun rises."
    )


def test_talking_mouths_move_one_at_a_time_and_every_other_mouth_stays_closed() -> None:
    prompt = build_video_prompt(
        motion_prompt="The woman on the left smiles.",
        style_prompt="",
        mouth_motion=MouthMotion.talking,
        aspect_ratio="9:16",
    )

    instruction = MOUTH_INSTRUCTIONS[MouthMotion.talking]
    assert instruction in prompt
    assert "only the one character" in instruction and "every other mouth stays closed" in (
        instruction
    )


def _timed(line: DialogueLine, duration_ms: int) -> None:
    add_line_audio(line, ContentStatus.approved).duration_ms = duration_ms


def test_an_episode_scene_times_its_lines_like_the_render() -> None:
    series = make_series()
    gunay = add_character(series, "Günay")
    aydan = add_character(series, "Aydan")
    murad = add_character(series, "Murad")
    project = make_episode(series, [gunay, aydan, murad])
    scene = add_cartoon_scene(project, [gunay, aydan])
    _timed(add_line(scene, None, "Once."), 1000)
    _timed(add_line(scene, gunay, "Salam."), 2000)
    _timed(add_line(scene, gunay, "Necəsən?"), 1500)
    _timed(add_line(scene, murad, "Gəldim!"), 1000)

    text = scene_speech(project, scene, DialogueGaps(same_speaker_ms=300, speaker_change_ms=500))

    # Gaps: 500 ms when the speaker changes, 300 ms for the same speaker.
    assert text.splitlines() == [
        "- 0.0-1.0 s, Narrator (off screen): Once.",
        "- 1.5-3.5 s, Günay (in the picture): Salam.",
        "- 3.8-5.3 s, Günay (in the picture): Necəsən?",
        "- 5.8-6.8 s, Murad (off screen): Gəldim!",
    ]


def test_an_episode_scene_without_measured_audio_has_no_times() -> None:
    series = make_series()
    ada = add_character(series, "Ada")
    project = make_episode(series, [ada])
    scene = add_cartoon_scene(project, [ada])
    add_line(scene, ada, "Hi!")

    text = scene_speech(project, scene, DialogueGaps(same_speaker_ms=350, speaker_change_ms=550))

    assert text == "- Ada (in the picture): Hi!"
