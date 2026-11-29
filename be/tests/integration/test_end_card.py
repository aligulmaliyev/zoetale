"""M45: the Zoetale end card is decided by the owner's plan when the work is queued, and a
render with it ends with 1.6 s of the sting, in silence."""

import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.enums import ContentStatus, ProjectStage, UserRole
from app.db.models.asset import RenderAsset
from app.db.models.user import User
from app.media.end_card import END_CARD_MS
from app.media.ffmpeg import run_ffmpeg, run_ffmpeg_for_stderr
from app.media.probe import probe_duration_ms
from app.services import render_service
from app.services.entitlements import owner_has_end_card
from app.services.export_service import (
    CompilationEpisodeMedia,
    CompilationInputs,
    cleanup_compilation,
    produce_compilation,
)
from app.services.project_loading import get_project
from app.services.render_service import cleanup_render, produce_render
from app.storage.local import LocalStorage
from tests.factories import add_audio, add_clip, add_image, add_scene, make_project

CS = ContentStatus
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")


async def _user(
    db_session: AsyncSession, *, role: UserRole = UserRole.user, overrides: dict[str, object]
) -> User:
    user = User(
        email=f"{uuid.uuid4().hex[:8]}@example.com",
        display_name="Ada",
        role=role,
        acknowledgements=[],
        entitlement_overrides=overrides,
    )
    db_session.add(user)
    await db_session.flush()
    return user


async def test_the_free_plan_has_the_end_card_and_admins_never_do(
    db_session: AsyncSession,
) -> None:
    free = await _user(db_session, overrides={})
    removed = await _user(db_session, overrides={"end_card": False})
    admin = await _user(db_session, role=UserRole.admin, overrides={})

    assert await owner_has_end_card(db_session, free.id) is True
    assert await owner_has_end_card(db_session, removed.id) is False
    assert await owner_has_end_card(db_session, admin.id) is False
    assert await owner_has_end_card(db_session, uuid.uuid4()) is False


async def _render_ready_project(db_session: AsyncSession, owner: User) -> uuid.UUID:
    project = make_project(ProjectStage.render)
    project.owner_id = owner.id
    scene = add_scene(project)
    add_image(scene, CS.approved)
    audio = add_audio(scene, CS.approved)
    audio.file_path, audio.duration_ms = "voice.mp3", 3000
    clip = add_clip(scene, CS.approved)
    clip.file_path, clip.duration_ms = "clip.mp4", 4000
    db_session.add(project)
    await db_session.commit()
    return project.id


async def _queue(db_session: AsyncSession, project_id: uuid.UUID) -> RenderAsset:
    locked = await get_project(db_session, project_id, for_update=True)
    await render_service.queue_render(db_session, locked, burn_subtitles=False)
    render = (await get_project(db_session, project_id)).current_render
    assert render is not None
    return render


async def test_a_queued_render_keeps_the_plan_it_was_queued_with(
    db_session: AsyncSession,
) -> None:
    owner = await _user(db_session, overrides={})
    first = await _queue(db_session, await _render_ready_project(db_session, owner))
    assert first.has_end_card is True

    # The plan changes: the queued version keeps its card, a render queued now has none.
    owner.entitlement_overrides = {"end_card": False}
    await db_session.commit()
    await db_session.refresh(first)
    assert first.has_end_card is True
    second = await _queue(db_session, await _render_ready_project(db_session, owner))
    assert second.has_end_card is False


async def _write(storage: LocalStorage, relative_path: str, arguments: list[str]) -> Path:
    path = storage.resolve(relative_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg(
        ["-hide_banner", "-loglevel", "error", "-y", *arguments, str(path)], timeout_seconds=60
    )
    return path


async def _max_volume_db(path: Path, *, from_ms: int) -> float:
    stderr = await run_ffmpeg_for_stderr(
        [
            "-hide_banner",
            "-nostats",
            "-ss",
            f"{from_ms / 1000:.3f}",
            "-i",
            str(path),
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        timeout_seconds=60,
    )
    value = stderr.split("max_volume:")[1].split("dB")[0].strip()
    return float(value)


@needs_ffmpeg
async def test_a_render_with_the_end_card_ends_with_it_in_silence(storage: LocalStorage) -> None:
    project = make_project(ProjectStage.render)
    project.id = uuid.uuid4()
    scene = add_scene(project)
    scene.id = uuid.uuid4()
    add_image(scene, CS.approved)
    audio = add_audio(scene, CS.approved)
    clip = add_clip(scene, CS.approved, segment_seconds=[4])
    audio.file_path = "voice.mp3"
    voice = await _write(
        storage,
        audio.file_path,
        ["-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ac", "1"],
    )
    audio.duration_ms = await probe_duration_ms(voice)
    clip.file_path = "clip.mp4"
    video = await _write(
        storage, clip.file_path, ["-f", "lavfi", "-i", "testsrc=size=128x72:rate=24:duration=4"]
    )
    clip.duration_ms = await probe_duration_ms(video)

    plain = await produce_render(project, storage=storage, burn_subtitles=False)
    plain_ms = await probe_duration_ms(plain)
    await cleanup_render(project, storage)

    output = await produce_render(project, storage=storage, burn_subtitles=False, has_end_card=True)
    try:
        carded_ms = await probe_duration_ms(output)
        tail_db = await _max_volume_db(output, from_ms=carded_ms - END_CARD_MS + 50)
        speech_db = await _max_volume_db(output, from_ms=0)
    finally:
        await cleanup_render(project, storage)

    assert carded_ms - plain_ms == pytest.approx(END_CARD_MS, abs=60)
    assert speech_db > -30
    assert tail_db < -80


@needs_ffmpeg
async def test_a_compilation_drops_the_episodes_end_cards_and_ends_with_one(
    storage: LocalStorage,
) -> None:
    episodes = []
    for number in (1, 2):
        name = f"episode-{number}.mp4"
        await _write(
            storage,
            name,
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x180:rate=30:duration=3",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=3",
                "-ac",
                "2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
            ],
        )
        # Each episode render "ends with its own card": its last 1.6 s are cut.
        episodes.append(
            CompilationEpisodeMedia(
                number=number,
                title=name,
                render_id=uuid.uuid4(),
                render_path=name,
                duration_ms=3000,
                has_end_card=True,
            )
        )
    inputs = CompilationInputs(
        series_id=uuid.uuid4(),
        compilation_id=uuid.uuid4(),
        language="en-US",
        width_px=320,
        height_px=180,
        has_title_cards=False,
        title_card_seconds=1,
        background_path=None,
        episodes=tuple(episodes),
        has_end_card=True,
    )

    output = await produce_compilation(inputs, storage=storage)
    try:
        duration_ms = await probe_duration_ms(output)
        tail_db = await _max_volume_db(output, from_ms=duration_ms - END_CARD_MS + 50)
    finally:
        await cleanup_compilation(inputs.series_id, inputs.compilation_id, storage)

    assert inputs.total_ms == 2 * (3000 - END_CARD_MS) + END_CARD_MS
    assert duration_ms == pytest.approx(inputs.total_ms, abs=80)
    assert tail_db < -80
