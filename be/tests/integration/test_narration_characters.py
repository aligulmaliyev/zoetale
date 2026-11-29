"""M34: library characters in narration projects: the cast rules, the references a scene
image sends, and the invalidations a library character's look causes (§5)."""

import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import CastLook, CharacterView, ContentStatus, ProjectStage
from app.db.models.character import Character
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.scene import Scene
from app.db.models.scene_character import SceneCharacter
from app.db.models.series import Series
from app.services.project_loading import get_project
from app.services.storyboard_service import (
    FIRST_SCENE_NOTE,
    _prompt_characters,
    build_image_prompt,
    load_scene_references,
)
from app.storage.local import LocalStorage
from tests.factories import (
    add_character,
    add_design,
    add_image,
    add_scene,
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import tiny_png
from tests.integration.series_support import body_of, save, write_design_files

CS = ContentStatus
NEW_PROJECT = {
    "title": "Volcanoes",
    "topic": "How volcanoes work",
    "language": "en-US",
    "voice_name": "Kore",
    "aspect_ratio": "16:9",
    "target_duration_seconds": 30,
    "style_prompt": "watercolor",
}


def _library(*names: str) -> tuple[Series, list[Character]]:
    library = make_series()
    library.is_library = True
    return library, [add_character(library, name) for name in names]


def _narration(
    stage: ProjectStage,
    cast: list[Character],
    *,
    shown_in: tuple[int, ...] = (0,),
    scene_count: int = 2,
    image_status: ContentStatus | None = CS.approved,
) -> Project:
    """A narration project casting `cast`; the scenes in `shown_in` show all of it."""
    project = make_project(stage)
    project.library_cast_links = [
        ProjectCharacter(character_id=character.id, character=character, position=position)
        for position, character in enumerate(cast)
    ]
    for index in range(scene_count):
        scene = add_scene(project)
        scene.lines = []
        scene.character_links = (
            [
                SceneCharacter(character_id=character.id, position=position)
                for position, character in enumerate(cast)
            ]
            if index in shown_in
            else []
        )
        if image_status is not None:
            add_image(scene, image_status)
    return project


def _image_statuses(body: dict[str, object]) -> list[str]:
    scenes = body["scenes"]
    assert isinstance(scenes, list)
    return [scene["current_image"]["status"] for scene in scenes]


# --- The cast --------------------------------------------------------------------------------


async def test_a_new_project_casts_library_characters(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    await save(db_session, library)

    body = body_of(
        await api_client.post("/projects", json={**NEW_PROJECT, "character_ids": [str(luna.id)]}),
        201,
    )

    assert [member["name"] for member in body["library_cast"]] == ["Luna"]
    assert body["library_cast"][0]["has_approved_main"] is True
    assert body["cast"] == []


async def test_who_may_join_a_narration_cast(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna, mira, kai, ivo, ada) = _library("Luna", "Mira", "Kai", "Ivo", "Ada")
    sketch = add_character(library, "Sketch", design_status=None)
    add_design(sketch, CharacterView.main, CS.pending_approval)
    retired = add_character(library, "Retired")
    retired.archived_at = datetime.now(UTC)
    series = make_series()
    outsider = add_character(series, "Outsider")
    project = _narration(ProjectStage.storyboard, [])
    await save(db_session, library, series, project)
    cast_url = f"/projects/{project.id}/cast"

    def add(character_id: uuid.UUID) -> dict[str, str]:
        return {"character_id": str(character_id)}

    first = body_of(await api_client.post(cast_url, json=add(luna.id)))
    statuses = [
        (await api_client.post(cast_url, json=add(character_id))).status_code
        for character_id in (luna.id, sketch.id, retired.id, outsider.id, uuid.uuid4())
    ]
    for character in (mira, kai, ivo):
        body_of(await api_client.post(cast_url, json=add(character.id)))
    full = await api_client.post(cast_url, json=add(ada.id))

    # Adding changes nothing in the scenes.
    assert _image_statuses(first) == ["approved", "approved"]
    assert statuses == [409, 409, 409, 422, 404]
    assert full.status_code == 409


async def test_a_cast_member_shown_in_a_scene_cannot_be_removed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna])
    await save(db_session, library, project)
    scene_id = project.scenes[0].id

    busy = await api_client.delete(f"/projects/{project.id}/cast/{luna.id}")
    edited = body_of(await api_client.patch(f"/scenes/{scene_id}", json={"character_ids": []}))
    removed = await api_client.delete(f"/projects/{project.id}/cast/{luna.id}")

    assert busy.status_code == 409
    assert edited["scene"]["current_image"]["status"] == "draft"
    assert [item["reason"] for item in edited["invalidations"]] == ["scene_characters_edited"]
    assert removed.status_code == 204
    after = body_of(await api_client.get(f"/projects/{project.id}"))
    assert after["library_cast"] == []


async def test_a_scene_shows_only_cast_members(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna, mira) = _library("Luna", "Mira")
    project = _narration(ProjectStage.storyboard, [luna], shown_in=())
    await save(db_session, library, project)
    scene_id = project.scenes[0].id

    outside = await api_client.patch(f"/scenes/{scene_id}", json={"character_ids": [str(mira.id)]})
    shown = body_of(
        await api_client.patch(f"/scenes/{scene_id}", json={"character_ids": [str(luna.id)]})
    )

    assert outside.status_code == 422
    assert shown["scene"]["character_ids"] == [str(luna.id)]
    assert shown["scene"]["current_image"]["status"] == "draft"


async def test_a_library_character_in_a_narration_cast_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.completed, [luna], shown_in=())
    await save(db_session, library, project)

    character = await api_client.delete(f"/characters/{luna.id}")
    whole_library = await api_client.delete(f"/series/{library.id}")

    assert (character.status_code, whole_library.status_code) == (409, 409)
    assert character.json()["error"]["details"]["project_ids"] == [str(project.id)]


# --- References --------------------------------------------------------------------------------


async def test_a_scene_showing_a_character_sends_its_views_then_scene_one(
    db_session: AsyncSession, storage: LocalStorage
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna], shown_in=(0, 1), scene_count=3)
    await write_design_files(storage, library)
    first_image = project.scenes[0].current_image
    assert first_image is not None
    first_image.file_path = f"projects/{project.id}/images/first.png"
    await storage.write_bytes(first_image.file_path, tiny_png())
    await save(db_session, library, project)
    loaded = await get_project(db_session, project.id)

    first = await load_scene_references(loaded, loaded.scenes[0], storage)
    second = await load_scene_references(loaded, loaded.scenes[1], storage)
    plain = await load_scene_references(loaded, loaded.scenes[2], storage)

    # Scene 1 shows Luna: her four views, no scene reference (it is scene 1).
    assert [entry["type"] for entry in first.snapshot] == ["character_design"] * 4
    assert (first.reference_image, first.style_references, first.prompt_note) == (None, [], "")
    # Another scene showing her: the views first, then scene 1's image, with the note.
    assert [entry["type"] for entry in second.snapshot] == ["character_design"] * 4 + ["image"]
    assert (len(second.character_references), len(second.style_references)) == (4, 1)
    assert second.prompt_note == FIRST_SCENE_NOTE
    # A scene without a character is sent exactly as before M34.
    assert plain.reference_image is not None and plain.character_references == ()
    assert [entry["type"] for entry in plain.snapshot] == ["image"]


async def test_a_character_without_an_approved_main_blocks_the_image(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna], image_status=None)
    await save(db_session, library, project)
    main = luna.current_design(CharacterView.main)
    assert main is not None
    main.status = CS.pending_approval
    await db_session.flush()

    response = await api_client.post(f"/projects/{project.id}/images/generate", json={})

    assert response.status_code == 409
    assert "approved main design" in response.json()["error"]["message"]


# --- Invalidations ------------------------------------------------------------------------------


async def test_a_new_library_main_sends_narration_images_showing_it_to_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    in_progress = _narration(ProjectStage.voiceover, [luna])
    completed = _narration(ProjectStage.completed, [luna])
    await save(db_session, library, in_progress, completed)

    response = await api_client.post(f"/characters/{luna.id}/designs/main/regenerate")

    assert response.status_code == 202
    project = body_of(await api_client.get(f"/projects/{in_progress.id}"))
    # The scene showing Luna goes back; the one without her stays.
    assert _image_statuses(project) == ["draft", "approved"]
    assert project["stage"] == "storyboard"
    frozen = body_of(await api_client.get(f"/projects/{completed.id}"))
    assert _image_statuses(frozen) == ["approved", "approved"]
    assert frozen["stage"] == "completed"


async def test_a_turnaround_view_leaving_approved_reaches_narration_images(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna])
    await save(db_session, library, project)

    response = await api_client.post(f"/characters/{luna.id}/designs/side/regenerate")

    assert response.status_code == 202
    body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert _image_statuses(body) == ["draft", "approved"]


async def test_a_library_look_cannot_change_while_a_narration_image_generates(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna], image_status=CS.generating)
    await save(db_session, library, project)

    regenerate = await api_client.post(f"/characters/{luna.id}/designs/main/regenerate")
    edit = await api_client.patch(
        f"/characters/{luna.id}", json={"visual_description": "A taller grey cat."}
    )

    assert (regenerate.status_code, edit.status_code) == (409, 409)


async def test_a_library_character_renamed_changes_nothing_in_narration(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.storyboard, [luna])
    await save(db_session, library, project)

    response = body_of(await api_client.patch(f"/characters/{luna.id}", json={"name": "Lunara"}))

    assert response["invalidations"] == []
    body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert _image_statuses(body) == ["approved", "approved"]


# --- M34b: the look of a cast member ---------------------------------------------------------


async def test_a_cast_members_look_defaults_from_the_style_and_is_drawn_so(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    await save(db_session, library)

    styled = body_of(
        await api_client.post("/projects", json={**NEW_PROJECT, "character_ids": [str(luna.id)]}),
        201,
    )
    plain = body_of(
        await api_client.post(
            "/projects",
            json={**NEW_PROJECT, "style_prompt": "", "character_ids": [str(luna.id)]},
        ),
        201,
    )

    assert styled["library_cast"][0]["look"] == "project_style"
    assert plain["library_cast"][0]["look"] == "library"
    project = await get_project(db_session, uuid.UUID(styled["id"]))
    prompt = build_image_prompt(
        style_prompt="watercolor",
        image_prompt="Luna by the sea.",
        aspect_ratio="16:9",
        characters=_prompt_characters(project, add_scene_showing(project, luna), 4),
        characters_prompt="narration_scene_characters",
    )
    assert 'render Luna in this video\'s style ("watercolor")' in prompt


def add_scene_showing(project: Project, character: Character) -> Scene:
    scene = Scene(narration="", image_prompt="", position=99)
    scene.character_links = [SceneCharacter(character_id=character.id, position=0)]
    return scene


async def test_changing_a_cast_members_look_sends_its_scenes_images_to_draft(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (luna,) = _library("Luna")
    project = _narration(ProjectStage.voiceover, [luna])
    generating = _narration(ProjectStage.storyboard, [luna], image_status=CS.generating)
    await save(db_session, library, project, generating)
    url = f"/projects/{project.id}/cast/{luna.id}"

    changed = body_of(await api_client.patch(url, json={"look": "project_style"}))
    again = body_of(await api_client.patch(url, json={"look": "project_style"}))
    blocked = await api_client.patch(
        f"/projects/{generating.id}/cast/{luna.id}", json={"look": "project_style"}
    )

    assert [item["reason"] for item in changed["invalidations"]] == [
        "cast_look_changed",
        "upstream_incomplete",
    ]
    assert _image_statuses(changed) == ["draft", "approved"]
    assert changed["stage"] == "storyboard"
    assert changed["library_cast"][0]["look"] == "project_style"
    assert again["invalidations"] == []
    assert blocked.status_code == 409


# --- Replace (M37) ---------------------------------------------------------------------------


async def test_a_cast_member_is_replaced_in_its_scenes_and_prompts(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    """M37: the new character takes the old one's place, look, scenes, and name in the image
    prompts; those images go to draft (`cast_replaced`), the others stay."""
    library, (kama, farid) = _library("Kama", "Farid")
    project = _narration(ProjectStage.storyboard, [kama], shown_in=(0,), scene_count=3)
    project.library_cast_links[0].look = CastLook.project_style
    project.scenes[0].image_prompt = "Medium shot. Kama waters the garden."
    project.scenes[1].image_prompt = "Close-up of Kama's hands."
    project.scenes[2].image_prompt = "Wide shot of an empty garden; kamaz truck outside."
    await save(db_session, library, project)

    body = body_of(
        await api_client.post(
            f"/projects/{project.id}/cast/{kama.id}/replace",
            json={"with_character_id": str(farid.id)},
        )
    )

    assert [member["name"] for member in body["library_cast"]] == ["Farid"]
    assert body["library_cast"][0]["look"] == "project_style"
    scenes = body["scenes"]
    assert scenes[0]["character_ids"] == [str(farid.id)]
    assert [scene["image_prompt"] for scene in scenes] == [
        "Medium shot. Farid waters the garden.",
        "Close-up of Farid's hands.",
        "Wide shot of an empty garden; kamaz truck outside.",
    ]
    assert _image_statuses(body) == ["draft", "draft", "approved"]
    assert {item["reason"] for item in body["invalidations"] if item["item_type"] == "image"} == {
        "cast_replaced"
    }


async def test_replacing_a_cast_member_is_refused_when_it_cannot_happen(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library, (kama, farid, mira) = _library("Kama", "Farid", "Mira")
    project = _narration(
        ProjectStage.storyboard, [kama, mira], shown_in=(0,), image_status=CS.generating
    )
    episode_series = make_series()
    hero = add_character(episode_series, "Hero")
    episode = make_episode(episode_series, [hero])
    await save(db_session, library, project, episode_series, episode)
    url = f"/projects/{project.id}/cast/{kama.id}/replace"

    generating = await api_client.post(url, json={"with_character_id": str(farid.id)})
    already = await api_client.post(url, json={"with_character_id": str(mira.id)})
    outside = await api_client.post(
        f"/projects/{project.id}/cast/{farid.id}/replace",
        json={"with_character_id": str(mira.id)},
    )
    on_episode = await api_client.post(
        f"/projects/{episode.id}/cast/{hero.id}/replace",
        json={"with_character_id": str(farid.id)},
    )

    assert generating.status_code == 409
    assert already.status_code == 409
    assert outside.status_code == 404
    assert on_episode.status_code == 422
