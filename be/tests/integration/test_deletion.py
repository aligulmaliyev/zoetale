"""M38: deleting (data loss). "Free up space" never deletes a protected version (current,
highest, the restore take of work in progress, referenced, in a compilation, busy); bulk
delete keeps each item's own 409s and skips another user's items; a library character in a
narration cast cannot be deleted."""

import uuid
from datetime import UTC, datetime

from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, JobStatus, JobType, ProjectStage
from app.db.models.asset import ImageAsset, VideoClipAsset
from app.db.models.compilation import Compilation, CompilationEpisode
from app.db.models.job import Job
from app.db.models.project import Project
from app.db.models.project_character import ProjectCharacter
from app.db.models.scene import Scene
from app.db.models.user import User
from app.services.cleanup_service import _Version, deletable
from app.storage.local import LocalStorage
from tests.factories import (
    add_character,
    add_clip,
    add_image,
    add_scene,
    make_completed_episode,
    make_project,
    make_series,
)

CS = ContentStatus


# --- The protection rules (pure) -----------------------------------------------------------------


def _version(
    number: int,
    *,
    is_current: bool = False,
    status: ContentStatus = CS.draft,
    is_in_progress: bool = False,
    owner_id: uuid.UUID | None = None,
    slot: str = "a",
) -> _Version:
    return _Version(
        asset_type="images",
        id=uuid.uuid5(uuid.NAMESPACE_OID, f"{slot}{number}"),
        slot=("images", slot),
        version=number,
        is_current=is_current,
        status=status,
        created_at=datetime.now(UTC),
        paths=(f"v{number}.jpg", None),
        owner_type="project",
        owner_id=owner_id or uuid.UUID(int=1),
        owner_title="P",
        is_in_progress=is_in_progress,
    )


def _numbers(versions: list[_Version]) -> list[int]:
    return sorted(item.version for item in versions)


def test_the_current_and_the_highest_version_are_never_deleted() -> None:
    finished = [_version(1), _version(2, is_current=True, status=CS.approved), _version(3)]

    assert _numbers(deletable(finished, set(), set())) == [1]


def test_work_in_progress_keeps_the_take_a_restore_would_bring_back() -> None:
    approved = [
        _version(1, is_in_progress=True),
        _version(2, is_in_progress=True),
        _version(3, is_current=True, status=CS.approved, is_in_progress=True),
    ]
    waiting = [
        _version(1, is_in_progress=True),
        _version(2, is_in_progress=True),
        _version(3, is_current=True, status=CS.draft, is_in_progress=True),
    ]

    assert _numbers(deletable(approved, set(), set())) == [1]
    assert deletable(waiting, set(), set()) == []


def test_referenced_and_busy_versions_are_kept() -> None:
    versions = [_version(1), _version(2), _version(3, is_current=True, status=CS.approved)]

    assert _numbers(deletable(versions, {versions[0].id}, set())) == [2]
    assert deletable(versions, set(), {uuid.UUID(int=1)}) == []


def test_a_version_without_a_file_is_not_offered() -> None:
    empty = _version(1)
    empty = _Version(**{**empty.__dict__, "paths": (None, None)})

    assert deletable([empty, _version(2, is_current=True)], set(), set()) == []


# --- Free up space, end to end -------------------------------------------------------------------


async def _with_file(storage: LocalStorage, path: str, size: int = 100) -> str:
    await storage.write_bytes(path, b"x" * size)
    return path


async def _images(
    db_session: AsyncSession, storage: LocalStorage, project: Project, scene: Scene
) -> list[ImageAsset]:
    images = [
        add_image(scene, CS.draft, version=1, is_current=False),
        add_image(scene, CS.draft, version=2, is_current=False),
        add_image(scene, CS.approved, version=3),
    ]
    await db_session.flush()
    for image in images:
        image.file_path = await _with_file(
            storage, f"projects/{project.id}/images/{scene.id}/v{image.version}.jpg"
        )
    return images


async def test_free_up_space_deletes_only_unprotected_versions_with_their_files(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    completed = make_project(ProjectStage.completed)
    scene = add_scene(completed)
    in_progress = make_project(ProjectStage.storyboard)
    other_scene = add_scene(in_progress)
    in_compilation_series, episode, _, _ = make_completed_episode()
    stranger = User(email="stranger@example.com", acknowledgements=[])
    db_session.add(stranger)
    await db_session.flush()
    theirs = make_project(ProjectStage.completed)
    theirs.owner_id = stranger.id
    their_scene = add_scene(theirs)
    db_session.add_all([completed, in_progress, in_compilation_series, theirs])
    await db_session.flush()

    done = await _images(db_session, storage, completed, scene)
    started = await _images(db_session, storage, in_progress, other_scene)
    their_images = await _images(db_session, storage, theirs, their_scene)
    # An old clip made from image v2 keeps v2 (rule 4); the old clip itself may go.
    scene.current_image = done[1]
    old_clip = add_clip(scene, CS.draft, version=1, is_current=False)
    scene.current_image = done[2]
    add_clip(scene, CS.approved, version=2)
    await db_session.flush()
    old_clip.file_path = await _with_file(
        storage, f"projects/{completed.id}/clips/{scene.id}/v1.mp4"
    )
    segment = await _with_file(
        storage, f"projects/{completed.id}/clips/{scene.id}/v1/segment-0.mp4"
    )
    # The completed episode is in a compilation: nothing of it may go (rule 5).
    episode_image = add_image(episode.scenes[0], CS.draft, version=9, is_current=False)
    compilation = Compilation(series_id=in_compilation_series.id, title="Best of")
    db_session.add(compilation)
    await db_session.flush()
    db_session.add(
        CompilationEpisode(compilation_id=compilation.id, project_id=episode.id, position=0)
    )
    episode_image.file_path = await _with_file(storage, f"projects/{episode.id}/images/x/v9.jpg")
    await db_session.flush()

    listed = (await api_client.get("/account/cleanup")).json()

    offered = {version["asset_id"] for group in listed["groups"] for version in group["versions"]}
    assert offered == {str(done[0].id), str(old_clip.id), str(started[0].id)}
    assert listed["total_bytes"] == 400

    chosen = [
        *({"asset_type": "images", "asset_id": str(image.id)} for image in (*done, *started)),
        {"asset_type": "clips", "asset_id": str(old_clip.id)},
        {"asset_type": "images", "asset_id": str(their_images[0].id)},
        {"asset_type": "images", "asset_id": str(episode_image.id)},
    ]
    result = (await api_client.post("/account/cleanup", json={"items": chosen})).json()

    assert result == {"deleted_count": 3, "skipped_count": 6, "freed_bytes": 400}
    remaining = set(await db_session.scalars(select(ImageAsset.id)))
    assert done[0].id not in remaining and started[0].id not in remaining
    assert {done[1].id, done[2].id, started[1].id, their_images[0].id} <= remaining
    assert await db_session.get(VideoClipAsset, old_clip.id) is None
    assert not storage.resolve(done[0].file_path or "").exists()
    assert not storage.resolve(segment).exists()
    assert storage.resolve(done[2].file_path or "").exists()
    assert storage.resolve(their_images[0].file_path or "").exists()


async def test_a_busy_project_offers_nothing(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    project = make_project(ProjectStage.completed)
    scene = add_scene(project)
    db_session.add(project)
    await db_session.flush()
    await _images(db_session, storage, project, scene)
    db_session.add(
        Job(
            job_type=JobType.render_video,
            status=JobStatus.queued,
            owner_id=project.owner_id,
            project_id=project.id,
            payload={},
        )
    )
    await db_session.flush()

    assert (await api_client.get("/account/cleanup")).json()["groups"] == []


# --- Bulk delete ---------------------------------------------------------------------------------


async def test_bulk_delete_keeps_each_items_own_rules(
    api_client: AsyncClient, db_session: AsyncSession, storage: LocalStorage
) -> None:
    free = make_project()
    busy = make_project()
    busy.title = "Busy"
    stranger = User(email="stranger@example.com", acknowledgements=[])
    db_session.add_all([free, busy, stranger])
    await db_session.flush()
    theirs = make_project()
    theirs.owner_id = stranger.id
    db_session.add(theirs)
    db_session.add(
        Job(
            job_type=JobType.generate_script,
            status=JobStatus.running,
            owner_id=busy.owner_id,
            project_id=busy.id,
            payload={},
        )
    )
    await db_session.flush()
    await db_session.commit()
    free_id, busy_id, their_id = free.id, busy.id, theirs.id
    await _with_file(storage, f"projects/{free_id}/renders/v1.mp4", 1000)
    items = [{"type": "project", "id": str(id_)} for id_ in (free_id, busy_id, their_id)]

    preview = (await api_client.post("/deletions/preview", json={"items": items})).json()
    result = await api_client.post("/deletions", json={"items": items})

    by_id = {item["id"]: item for item in preview["items"]}
    assert by_id[str(free_id)]["bytes"] == 1000 and by_id[str(free_id)]["problem"] is None
    assert by_id[str(busy_id)]["problem"] is not None
    assert by_id[str(their_id)]["code"] == "not_found"
    assert preview["total_bytes"] == 1000
    body = result.json()
    assert body["deleted"] == [{"type": "project", "id": str(free_id)}]
    assert {(item["id"], item["code"]) for item in body["skipped"]} == {
        (str(busy_id), "invalid_transition"),
        (str(their_id), "not_found"),
    }
    assert body["freed_bytes"] == 1000
    assert await db_session.get(Project, busy_id) is not None
    assert await db_session.get(Project, their_id) is not None
    assert not storage.resolve(f"projects/{free_id}").exists()


async def test_a_library_character_in_a_narration_cast_cannot_be_deleted(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    library = make_series()
    library.is_library = True
    character = add_character(library, "Bulaq")
    project = make_project()
    project.library_cast_links = [
        ProjectCharacter(character_id=character.id, character=character, position=0)
    ]
    db_session.add_all([library, project])
    await db_session.commit()
    character_id, project_id = character.id, project.id

    single = await api_client.delete(f"/characters/{character_id}")
    bulk = await api_client.post(
        "/deletions", json={"items": [{"type": "character", "id": str(character_id)}]}
    )

    assert single.status_code == 409
    assert bulk.json()["deleted"] == [] and bulk.json()["skipped"][0]["code"] == (
        "invalid_transition"
    )

    await db_session.execute(
        delete(ProjectCharacter).where(ProjectCharacter.project_id == project_id)
    )
    await db_session.commit()
    assert (await api_client.delete(f"/characters/{character_id}")).status_code == 204
