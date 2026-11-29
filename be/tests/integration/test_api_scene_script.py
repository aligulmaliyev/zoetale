"""Changing a scene's script: splitting it, merging it with the next, rewriting it."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus, ProjectStage
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.scene import Scene
from app.workers.handlers import JobContext, handle_rewrite_scene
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
    make_episode,
    make_project,
    make_series,
)
from tests.fakes.providers import FakeTextProvider
from tests.integration.series_support import body_of, save

CS = ContentStatus
MISSING_ID = uuid.uuid4()


def _narrated_project() -> tuple[Project, list[Scene]]:
    project = make_project(ProjectStage.animation)
    scenes = []
    for narration in ("First part. Second part.", "Third."):
        scene = add_scene(project)
        scene.narration = narration
        scene.motion_prompt = "Slow pan."
        add_image(scene, CS.approved)
        add_audio(scene, CS.approved)
        add_clip(scene, CS.approved)
        scenes.append(scene)
    add_render(project, CS.approved)
    return project, scenes


async def test_splits_narration_into_a_new_scene_after_it(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project, scenes = _narrated_project()
    await save(db_session, project)
    first = scenes[0]

    body = body_of(await api_client.post(f"/scenes/{first.id}/split", json={"at": 12}))

    assert body["scene"]["narration"] == "First part."
    assert body["scene"]["script_status"] == "pending_approval"
    assert body["scene"]["current_image"]["status"] == "approved"
    assert body["scene"]["current_audio"]["status"] == "draft"
    assert body["new_scene"]["narration"] == "Second part."
    assert body["new_scene"]["position"] == 1
    assert body["new_scene"]["image_prompt"] == body["scene"]["image_prompt"]
    assert body["new_scene"]["motion_prompt"] == "Slow pan."
    assert body["new_scene"]["current_image"] is None
    project_body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert [scene["narration"] for scene in project_body["scenes"]] == [
        "First part.",
        "Second part.",
        "Third.",
    ]
    assert project_body["current_render"]["status"] == "draft"
    assert project_body["stage"] == "script"


async def test_a_split_needs_text_on_both_sides(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project, scenes = _narrated_project()
    await save(db_session, project)
    first = scenes[0]

    for at in (0, 200):
        response = await api_client.post(f"/scenes/{first.id}/split", json={"at": at})
        assert response.status_code == 422, at


async def test_merges_the_next_scene_and_deletes_it(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project, scenes = _narrated_project()
    await save(db_session, project)
    first = scenes[0]

    body = body_of(await api_client.post(f"/scenes/{first.id}/merge-next"))

    assert body["scene"]["narration"] == "First part. Second part. Third."
    assert body["scene"]["current_audio"]["status"] == "draft"
    project_body = body_of(await api_client.get(f"/projects/{project.id}"))
    assert len(project_body["scenes"]) == 1
    last = await api_client.post(f"/scenes/{first.id}/merge-next")
    assert last.status_code == 409


async def test_splits_an_episode_scene_between_lines(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    tom = add_character(series, "Tom")
    episode = make_episode(series, [mira, tom], ProjectStage.voiceover)
    scene = add_cartoon_scene(episode, [mira, tom])
    for speaker, text in ((mira, "Hello."), (tom, "Hi."), (None, "Later that day.")):
        add_line_audio(add_line(scene, speaker, text), CS.approved)
    await save(db_session, series, episode)

    body = body_of(await api_client.post(f"/scenes/{scene.id}/split", json={"at": 1}))

    assert [line["text"] for line in body["scene"]["lines"]] == ["Hello."]
    assert body["scene"]["script_status"] == "pending_approval"
    assert [line["text"] for line in body["new_scene"]["lines"]] == ["Hi.", "Later that day."]
    assert [line["current_audio"] for line in body["new_scene"]["lines"]] == [None, None]
    assert body["new_scene"]["character_ids"] == [str(mira.id), str(tom.id)]
    for at in (0, 3):
        response = await api_client.post(f"/scenes/{scene.id}/split", json={"at": at})
        assert response.status_code == 422, at


async def test_merges_an_episode_scenes_lines_and_characters(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    tom = add_character(series, "Tom")
    episode = make_episode(series, [mira, tom], ProjectStage.storyboard)
    first = add_cartoon_scene(episode, [mira])
    add_line(first, mira, "Hello.")
    second = add_cartoon_scene(episode, [tom])
    add_line(second, tom, "Hi.")
    add_image(first, CS.approved)
    await save(db_session, series, episode)

    body = body_of(await api_client.post(f"/scenes/{first.id}/merge-next"))

    assert [line["text"] for line in body["scene"]["lines"]] == ["Hello.", "Hi."]
    assert body["scene"]["character_ids"] == [str(mira.id), str(tom.id)]
    assert body["scene"]["current_image"]["status"] == "draft"


async def test_merging_while_the_next_scene_generates_is_409(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    project, scenes = _narrated_project()
    clip = scenes[1].current_clip
    assert clip is not None
    clip.status = CS.generating
    await save(db_session, project)

    response = await api_client.post(f"/scenes/{scenes[0].id}/merge-next")

    assert response.status_code == 409


async def test_a_missing_scene_is_404(api_client: AsyncClient) -> None:
    assert (await api_client.post(f"/scenes/{MISSING_ID}/split", json={"at": 1})).status_code == 404
    assert (await api_client.post(f"/scenes/{MISSING_ID}/merge-next")).status_code == 404


# --- Rewrite -------------------------------------------------------------------------------------


async def test_a_rewrite_is_a_suggestion_that_changes_nothing(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    project, scenes = _narrated_project()
    await save(db_session, project)
    first = scenes[0]

    job = body_of(
        await api_client.post(f"/scenes/{first.id}/rewrite", json={"instruction": " shorter  "}),
        202,
    )
    assert job["job_type"] == "rewrite_scene"
    assert job["payload"] == {"instruction": "shorter"}
    again = await api_client.post(f"/scenes/{first.id}/rewrite", json={"instruction": "x"})
    assert again.status_code == 409

    stored = await db_session.get(Job, uuid.UUID(job["id"]))
    assert stored is not None
    await handle_rewrite_scene(db_session, stored, job_context)
    stored.status = JobStatus.succeeded
    await db_session.flush()

    finished = body_of(await api_client.get(f"/jobs/{job['id']}"))
    assert finished["scene_rewrite"]["narration"] == "FIRST PART. SECOND PART."
    assert finished["scene_rewrite"]["lines"] == []
    unchanged = body_of(await api_client.get(f"/projects/{project.id}"))
    assert unchanged["scenes"][0]["narration"] == "First part. Second part."
    provider = job_context.text_provider
    assert isinstance(provider, FakeTextProvider)
    assert provider.calls[-1]["next_text"] == "Third."


async def test_an_episode_rewrite_sees_speakers_and_keeps_its_lines(
    api_client: AsyncClient, db_session: AsyncSession, job_context: JobContext
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.script)
    scene = add_cartoon_scene(episode, [mira])
    add_line(scene, mira, "Hello.")
    add_line(scene, None, "The sun sets.")
    await save(db_session, series, episode)

    job = body_of(
        await api_client.post(f"/scenes/{scene.id}/rewrite", json={"instruction": "Funnier"}), 202
    )
    stored = await db_session.get(Job, uuid.UUID(job["id"]))
    assert stored is not None
    await handle_rewrite_scene(db_session, stored, job_context)

    assert stored.result is not None
    assert stored.result["lines"] == ["HELLO.", "THE SUN SETS."]
    provider = job_context.text_provider
    assert isinstance(provider, FakeTextProvider)
    assert provider.calls[-1]["lines"] == [("Mira", "Hello."), ("narrator", "The sun sets.")]


async def test_a_rewrite_needs_text_and_a_short_instruction(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    series = make_series()
    mira = add_character(series, "Mira")
    episode = make_episode(series, [mira], ProjectStage.script)
    empty = add_cartoon_scene(episode, [mira])
    await save(db_session, series, episode)

    no_lines = await api_client.post(f"/scenes/{empty.id}/rewrite", json={"instruction": "Short"})
    too_long = await api_client.post(f"/scenes/{empty.id}/rewrite", json={"instruction": "x" * 501})

    assert no_lines.status_code == 409
    assert too_long.status_code == 422
