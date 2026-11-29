import uuid
from datetime import UTC, datetime

from app.db.enums import CharacterView, ContentStatus, ProjectStage
from app.schemas.project import thumbnail_url
from app.schemas.series import cast_preview_urls
from app.services.review_service import review_count
from tests.factories import (
    add_audio,
    add_cartoon_scene,
    add_character,
    add_clip,
    add_image,
    add_line,
    add_line_audio,
    add_render,
    add_scene,
    make_completed_project,
    make_episode,
    make_project,
    make_series,
)


def test_nothing_waits_in_a_completed_project() -> None:
    assert review_count(make_completed_project()) == 0


def test_counts_every_pending_script_and_current_asset() -> None:
    project = make_project(ProjectStage.animation)
    first = add_scene(project, ContentStatus.pending_approval)
    add_image(first, ContentStatus.pending_approval)
    add_audio(first, ContentStatus.approved)
    add_clip(first, ContentStatus.pending_approval)
    second = add_scene(project, ContentStatus.approved)
    add_image(second, ContentStatus.draft)
    add_audio(second, ContentStatus.pending_approval)
    add_render(project, ContentStatus.pending_approval)

    # script + image + clip of the first scene, audio of the second, and the render.
    assert review_count(project) == 5


def test_older_versions_are_not_counted() -> None:
    project = make_project(ProjectStage.storyboard)
    scene = add_scene(project)
    add_image(scene, ContentStatus.pending_approval, version=1, is_current=False)
    add_image(scene, ContentStatus.approved, version=2)

    assert review_count(project) == 0


def test_counts_pending_line_audio_of_an_episode() -> None:
    series = make_series()
    hero = add_character(series, "Mira")
    episode = make_episode(series, [hero], ProjectStage.voiceover)
    scene = add_cartoon_scene(episode, [hero])
    add_line_audio(add_line(scene, hero), ContentStatus.pending_approval)
    add_line_audio(add_line(scene, None), ContentStatus.approved)
    add_line(scene, hero)

    assert review_count(episode) == 1


def test_the_poster_is_the_first_scene_image_with_a_file() -> None:
    project = make_project(ProjectStage.storyboard)
    add_scene(project)
    without_file = add_image(add_scene(project), ContentStatus.generating)
    with_file = add_image(add_scene(project), ContentStatus.pending_approval, version=3)
    with_file.id = uuid.uuid4()
    with_file.file_path = "projects/x/images/y/v3.jpg"

    assert without_file.file_path is None
    assert thumbnail_url(project) == f"/assets/images/{with_file.id}/file?v=3"


def test_a_project_without_images_has_no_poster() -> None:
    project = make_project()
    add_scene(project)

    assert thumbnail_url(project) is None


def test_the_series_card_shows_the_main_designs_of_its_first_characters() -> None:
    series = make_series()
    with_files = []
    for name in ("Mira", "Tom", "Ada", "Leo", "Zoe"):
        character = add_character(series, name)
        design = character.current_design(CharacterView.main)
        assert design is not None
        design.id = uuid.uuid4()
        design.file_path = f"series/x/characters/{name}/main/v1.png"
        with_files.append(design)
    archived = series.characters[1]
    archived.archived_at = datetime.now(UTC)
    without_design = add_character(series, "Kai", design_status=None)

    urls = cast_preview_urls(series)

    assert without_design.current_design(CharacterView.main) is None
    assert urls == [
        f"/assets/character-designs/{design.id}/file?v=1"
        for design in (with_files[0], with_files[2], with_files[3], with_files[4])
    ]
